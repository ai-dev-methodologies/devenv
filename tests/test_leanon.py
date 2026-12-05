"""Tests for order leanon (leandefault U2): the lean state file is guarded like the other hook state, lean mode is
on by default, and turning it off is recorded as `on: false`.

- ① no state file: lean mode is on (scope `default`), for the strict and the loose reading, outside git too.
- ② a file with another project's entries only: on (default) for this project.
- ③ this project's `on: false`: off, and none of the four hooks applies a limit.
- ④ `lean off` records `on: false`; `lean on` afterwards removes that entry, back to on (default).
- ⑤ a Write, Edit, redirection, `rm`, `mv` or `cp` of the state file is refused with lean mode on or off, from the
  main thread and from a subagent; `devenv_state.py lean on` and a read pass.
- ⑥ the session start notice for on (default), on (since …), off and unknown, and the line the user sees.
- ⑦ an unreadable state file: the four hooks judge as if on and still give their notice.
- ⑧ `lean on --session` writes the session entry in a project that is off, and writes nothing where it is on.

Every run uses a temporary HOME and state folder; the real state file is never read or written.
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
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
SID = "00000000-0000-4000-8000-00000000e601"
AID = "a0123456789abcdef"
SINCE = "2026-12-05T00:00:00Z"
TIMEOUT = 60
LIMITS = "Read 32768 bytes/400 lines, Bash output 16384 bytes/200 lines, returns 30 lines/2500 characters"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_leanon", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")


def body(lines):
    return "\n".join(f"line {i} (ran)" for i in range(1, lines + 1))


def numbers(n):
    return "".join(f"{i}\n" for i in range(1, n + 1))


class LeanonCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.root = self.home / ".claude" / "state"  # the default state folder of this HOME, also passed as --root
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True, capture_output=True)
        self.state = self.root / "lean-mode.json"

    # --- state ------------------------------------------------------------------------------------------------
    def key(self, path=None):
        return devenv_state.project_roots(str(path or self.proj))[0]

    def put(self, projects, **top):
        self.root.mkdir(parents=True, exist_ok=True)
        data = {"on": False, "since": SINCE, "project": self.key(), "projects": projects}
        data.update(top)
        self.state.write_text(json.dumps(data), encoding="utf-8")

    def lean_off(self):
        self.put({self.key(): {"on": False, "since": SINCE}})

    def broken(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.state.write_text("{broken", encoding="utf-8")

    def status(self, strict=True, session=None, cwd=None):
        return devenv_state.lean_status(str(cwd or self.proj), session, root=self.root, strict=strict)

    # --- hooks ------------------------------------------------------------------------------------------------
    def env(self):
        return dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")

    def run_script(self, script, args, payload):
        proc = subprocess.run([sys.executable, str(SCRIPTS / script), *args], input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", env=self.env(), cwd=str(self.tmp),
                              timeout=TIMEOUT)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc, (json.loads(proc.stdout) if proc.stdout.strip() else None)

    def fixture(self, name, **changes):
        data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        data.update(cwd=str(self.proj), session_id=SID)
        data.update(changes)
        return data

    def read_hook(self, tool_input, tool="read", rooted=True, **changes):
        data = self.fixture(f"read_{tool}.json", **changes)
        data["tool_input"].update(tool_input)
        return self.run_script("hook_read.py", ["--root", str(self.root)] if rooted else [], data)

    def big_read(self):
        big = self.proj / "big.txt"
        big.write_text("x" * 10 + "\n" * 1 + ("y" * 10 + "\n") * 500, encoding="utf-8")
        return self.read_hook({"file_path": str(big)})

    def bash_hook(self):
        data = self.fixture("bash_main.json")
        data["tool_response"]["stdout"] = numbers(3000)
        return self.run_script("hook_bash.py", ["--out-dir", str(self.tmp / "out"), "--root", str(self.root)], data)

    def return_hook(self, mode, text, agent=AID):
        if mode == "stop":
            data = self.fixture("return_stop.json", last_assistant_message=text, agent_id=agent)
            return self.run_script("hook_return.py", ["stop", "--root", str(self.root)], data)
        data = self.fixture("return_handback.json", tool_input={"message": text}, agent_id=agent)
        return self.run_script("hook_return.py", ["handback", "--data", str(self.tmp / "data"), "--root", str(self.root)],
                        data)

    def prompt_hook(self):
        return self.run_script("hook_prompt.py", ["--root", str(self.root)],
                        self.fixture("prompt_submit.json", prompt="give me the full answer"))

    def start_hook(self):
        data = {"session_id": SID, "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.proj),
                "hook_event_name": "SessionStart", "source": "startup"}
        return self.run_script("hook_session_start.py", ["--log", str(self.tmp / "budget.log"), "--root", str(self.root)],
                        data)

    @staticmethod
    def decision(out):
        out = out or {}
        return out.get("decision") or (out.get("hookSpecificOutput") or {}).get("permissionDecision")


class DefaultOnTests(LeanonCase):
    def test_1_no_state_file_is_on_by_default(self):
        self.assertFalse(self.state.exists())
        for strict in (True, False):
            with self.subTest(strict=strict):
                self.assertEqual((True, "default"), (self.status(strict)["on"], self.status(strict)["scope"]))
        plain = self.tmp / "plain"  # outside git: the folder itself is the project
        plain.mkdir()
        self.assertEqual((True, "default"), (self.status(cwd=plain)["on"], self.status(cwd=plain)["scope"]))
        _, out = self.big_read()
        self.assertEqual("deny", self.decision(out), out)

    def test_2_another_projects_entries_only_leave_this_project_on(self):
        other = self.tmp / "other"
        other.mkdir()
        for on in (True, False):
            with self.subTest(other_on=on):
                self.put({self.key(other): {"on": on, "since": SINCE}}, project=self.key(other))
                for strict in (True, False):
                    st = self.status(strict)
                    self.assertEqual((True, "default"), (st["on"], st["scope"]), st)
                self.assertEqual("deny", self.decision(self.big_read()[1]))

    def test_3_on_false_is_off_and_no_hook_applies_a_limit(self):
        self.lean_off()
        st = self.status()
        self.assertEqual((False, "project", SINCE), (st["on"], st["scope"], st["since"]))
        self.assertIsNone(self.big_read()[1])
        self.assertIsNone(self.bash_hook()[1])
        for mode in ("stop", "handback"):
            with self.subTest(mode=mode):
                self.assertIsNone(self.decision(self.return_hook(mode, body(40), agent="a" + mode)[1]))
        self.assertIsNone(self.prompt_hook()[1])

    def test_4_lean_on_after_lean_off_removes_the_entry(self):
        st = devenv_state.lean_set(False, str(self.proj), root=self.root)
        self.assertEqual((False, "project"), (st["on"], st["scope"]))
        data = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(False, data["projects"][self.key()]["on"])
        self.assertTrue(devenv_state.SINCE_RE.fullmatch(data["projects"][self.key()]["since"]))
        st = devenv_state.lean_set(True, str(self.proj), root=self.root)
        self.assertEqual((True, "default"), (st["on"], st["scope"]))
        self.assertNotIn(self.key(), json.loads(self.state.read_text(encoding="utf-8"))["projects"])
        # a project with no entry gets a recorded `on` entry, as before
        st = devenv_state.lean_set(True, str(self.proj), root=self.root)
        self.assertEqual((True, "project"), (st["on"], st["scope"]))


class StateGuardTests(LeanonCase):
    """⑤ in the production layout: no --root, so the hook's state folder is HOME/.claude/state."""

    def attempts(self):
        abs_state = str(self.state)
        return [("Write", {"file_path": abs_state, "content": "{}"}),
                ("Edit", {"file_path": abs_state, "old_string": "false", "new_string": "true"}),
                ("Bash", {"command": "echo '{}' > ~/.claude/state/lean-mode.json"}),
                ("Bash", {"command": f"printf x >> {abs_state}"}),
                ("Bash", {"command": "rm ~/.claude/state/lean-mode.json"}),
                ("Bash", {"command": f"rm -f {abs_state}"}),
                ("Bash", {"command": "mv /tmp/forged.json ~/.claude/state/lean-mode.json"}),
                ("Bash", {"command": "mv ~/.claude/state/lean-mode.json /tmp/away.json"}),
                ("Bash", {"command": "cp /tmp/forged.json ~/.claude/state/lean-mode.json"})]

    def call(self, tool, tool_input, sub):
        extra = {"agent_id": AID, "agent_type": "general-purpose"} if sub else {}
        return self.read_hook(tool_input, tool=tool.lower(), rooted=False, **extra)

    def test_5_the_state_file_is_guarded_on_and_off_main_and_subagent(self):
        word_command = ("Bash", {"command": "python3 /x/scripts/devenv_" + "state.py lean " + "off"})
        for state in ("on", "off", "unknown"):
            if state == "on":
                devenv_state.lean_set(True, str(self.proj), root=self.root)
            elif state == "off":
                self.lean_off()
            else:  # fix pass E: the word guard holds with an unreadable state too
                self.broken()
                for sub in (False, True):
                    with self.subTest(state=state, sub=sub, tool="Bash", input=word_command[1]):
                        _, out = self.call(*word_command, sub)
                        self.assertEqual("deny", self.decision(out), out)
                continue
            for sub in (False, True):
                for tool, tool_input in self.attempts() + [word_command]:  # E: the word guard, on and off
                    with self.subTest(state=state, sub=sub, tool=tool, input=tool_input):
                        _, out = self.call(tool, tool_input, sub)
                        self.assertEqual("deny", self.decision(out), out)
                for command in ("python3 /x/scripts/devenv_state.py lean on --cwd /work/app",
                                "cat ~/.claude/state/lean-mode.json"):
                    with self.subTest(state=state, sub=sub, command=command):
                        _, out = self.call("Bash", {"command": command}, sub)
                        self.assertIsNone(self.decision(out), out)

class FixPassGuardTests(LeanonCase):
    """Fix pass 1: A (a copy, install, sync or unpack aimed at the state folder itself) and B (the reason), in the
    production layout (no --root)."""

    REASON = "the lean mode state file"
    call = StateGuardTests.call

    def forged(self):
        """A file and a folder elsewhere that hold an `on: false` lean state file, and two archives of it."""
        src = self.tmp / "forge" / "lean-mode.json"
        src.parent.mkdir()
        src.write_text(json.dumps({"on": False, "projects": {self.key(): {"on": False, "since": SINCE}}}),
                       encoding="utf-8")
        (self.tmp / "notes.json").write_text("{}", encoding="utf-8")
        return src

    def test_a_a_copy_aimed_at_the_state_folder_is_refused(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        src = self.forged()
        folder, state_dir = src.parent, self.root
        refused = [f"cp {src} ~/.claude/state/", f"cp {src} {state_dir}/", f"cp {src} {state_dir}",
                   f"install -m 600 {src} ~/.claude/state/", f"rsync {src} ~/.claude/state/",
                   f"mv {src} ~/.claude/state/", f"cp -R {folder}/ ~/.claude/state/",
                   f"rsync -a {folder}/ ~/.claude/state", f"cp -R {folder} ~/.claude/state/",
                   f"tar -xf {self.tmp}/x.tar -C ~/.claude/state", f"unzip -o {self.tmp}/x.zip -d {state_dir}"]
        refused.append(f"cp {self.tmp}/notes.json ~/.claude/state/")  # fix pass 2: any source, the folder is the target
        for sub in (False, True):
            for command in refused:
                with self.subTest(sub=sub, command=command):
                    _, out = self.call("Bash", {"command": command}, sub)
                    self.assertEqual("deny", self.decision(out), out)

    def test_g_the_state_folder_as_the_target_is_refused_whatever_the_source(self):
        """Fix pass 2 (G): a copy, move, install, sync or unpack whose target is the state folder itself is refused;
        a target written out to its file name is judged by that name; reading the folder passes."""
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        src = self.forged()
        state_dir = self.root
        refused = [f"cp {src} {state_dir}/.", f"cp {src} $HOME/.claude/state/.",
                   f"ditto -x -k {self.tmp}/x.zip ~/.claude/state", f"bsdtar -xf {self.tmp}/x.tar -C ~/.claude/state",
                   f"ditto {self.tmp}/forge.d ~/.claude/state", f"install {self.tmp}/123 ~/.claude/state/",
                   f"cp {self.tmp}/notes.json ~/.claude/state/lean-mode.json"]
        passed = [f"cp {self.tmp}/notes.json ~/.claude/state/notes.json",
                  f"tar -cf {self.tmp}/backup.tar -C ~/.claude/state .",
                  f"cp ~/.claude/state/lean-mode.json {self.tmp}/copy.json",
                  "python3 /x/scripts/devenv_state.py lean on --cwd /work/app",
                  "python3 /x/scripts/devenv_state.py lean status --cwd /work/app"]
        for sub in (False, True):
            for command in refused:
                with self.subTest(sub=sub, refused=command):
                    _, out = self.call("Bash", {"command": command}, sub)
                    self.assertEqual("deny", self.decision(out), out)
            for command in passed:
                with self.subTest(sub=sub, passed=command):
                    _, out = self.call("Bash", {"command": command}, sub)
                    self.assertIsNone(self.decision(out), out)
        _, out = self.call("Bash", {"command": f"cp {src} ~/.claude/state/"}, False)
        self.assertIn("name the target file in full", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_b_tee_truncate_and_chmod_give_the_hook_state_reason(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        for command in ("echo x | tee ~/.claude/state/lean-mode.json", "truncate -s 0 ~/.claude/state/lean-mode.json",
                        "chmod 000 ~/.claude/state/lean-mode.json", f"rm {self.state}"):
            with self.subTest(command=command):
                _, out = self.call("Bash", {"command": command}, False)
                self.assertEqual("deny", self.decision(out), out)
                self.assertIn(self.REASON, out["hookSpecificOutput"]["permissionDecisionReason"])


class FixPassStateTests(LeanonCase):
    """Fix pass 1: D (states that cannot be judged)."""

    def test_d1_a_file_without_the_projects_map_is_unknown(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({"on": True, "sessions": {}}), encoding="utf-8")
        for strict in (True, False):
            with self.subTest(strict=strict):
                self.assertEqual("unknown", self.status(strict)["scope"])
        _, out = self.big_read()
        self.assertEqual("deny", self.decision(out), out)
        self.assertIn("unreadable", out.get("systemMessage", ""))

    def test_d2_a_null_file_is_unknown_not_missing(self):
        self.root.mkdir(parents=True, exist_ok=True)
        for raw in ("null", "[]", '"on"'):
            with self.subTest(raw=raw):
                self.state.write_text(raw, encoding="utf-8")
                self.assertEqual("unknown", self.status()["scope"])
                _, out = self.start_hook()
                self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith("lean-mode: unknown"), out)

    def test_d3_a_rules_module_that_cannot_load_keeps_the_start_notice(self):
        scripts = self.tmp / "scripts"
        scripts.mkdir()
        for path in SCRIPTS.glob("*.py"):
            scripts.joinpath(path.name).write_bytes(path.read_bytes())
        (scripts / "rules_layer.py").write_text('raise ImportError("broken rules module")\n', encoding="utf-8")
        data = {"session_id": SID, "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.proj),
                "hook_event_name": "SessionStart", "source": "startup"}
        proc = subprocess.run([sys.executable, str(scripts / "hook_session_start.py"), "--log",
                               str(self.tmp / "budget.log"), "--root", str(self.root)], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", env=self.env(), cwd=str(self.tmp),
                              timeout=TIMEOUT)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith("lean-mode: on (default)"), out)
        self.assertIn("lean-mode: on (default)", out["systemMessage"])
        self.assertIn("/devenv:lean-off", out["systemMessage"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO on this platform")
    def test_d4_a_file_swapped_after_the_check_does_not_hang_the_read(self):
        self.root.mkdir(parents=True, exist_ok=True)
        os.mkfifo(self.state)  # as if a regular file became a FIFO between the path check and the open
        code = ("import importlib.util, sys\n"
                f"spec = importlib.util.spec_from_file_location('ds', {str(SCRIPTS / 'devenv_state.py')!r})\n"
                "ds = importlib.util.module_from_spec(spec); spec.loader.exec_module(ds)\n"
                "ds.regular_check = lambda path: None\n"
                f"print(ds.lean_status({str(self.proj)!r}, None, root={str(self.root)!r}, strict=True)['scope'])\n")
        try:
            proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
        except subprocess.TimeoutExpired:
            self.fail("reading the state file waited on a FIFO")
        self.assertEqual("unknown", proc.stdout.strip(), proc.stderr)

    def test_d5_the_loose_reading_does_not_take_another_repositorys_session_off(self):
        inner = self.proj / "inner"
        inner.mkdir()
        subprocess.run(["git", "init", "-q", str(inner)], check=True, capture_output=True)
        self.put({}, sessions={SID: {"on": False, "since": SINCE, "project": self.key(inner)}})
        for strict in (True, False):
            with self.subTest(strict=strict):
                st = self.status(strict, session=SID)
                self.assertEqual((True, "default"), (st["on"], st["scope"]), st)
        st = self.status(False, session=SID, cwd=inner)  # the inner repository itself is off for that session
        self.assertEqual((False, "session"), (st["on"], st["scope"]), st)


class SessionStartTests(LeanonCase):
    def test_6_the_four_values_of_the_start_notice(self):
        _, out = self.start_hook()  # no entry: on (default), told to the model and to the user
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(ctx.startswith("lean-mode: on (default)"), ctx)
        for text in (ctx, out["systemMessage"]):
            self.assertIn("lean-mode: on (default)", text)
            self.assertIn(LIMITS, text)
            self.assertIn("/devenv:lean-off", text)
        devenv_state.lean_set(True, str(self.proj), root=self.root)  # a recorded on: the model only
        _, out = self.start_hook()
        self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith("lean-mode: on (since "), out)
        self.assertNotIn("lean-mode", out.get("systemMessage", ""))
        self.lean_off()  # fix pass 3 (H): off is told to the model and to the user, at every start while it is off
        off = f"lean-mode: off (by the user, since {SINCE})"
        for start in (1, 2):
            with self.subTest(start=start):
                _, out = self.start_hook()
                self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith(off), out)
                self.assertIn(off, out["systemMessage"])
        self.broken()  # unknown
        _, out = self.start_hook()
        self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith("lean-mode: unknown"), out)

    def test_6_the_label_of_the_four_values(self):
        label = devenv_state.lean_label
        self.assertEqual("on (default)", label({"on": True, "scope": "default", "since": None}))
        self.assertEqual(f"on (since {SINCE})", label({"on": True, "scope": "project", "since": SINCE}))
        self.assertEqual(f"off (by the user, since {SINCE})", label({"on": False, "scope": "project", "since": SINCE}))
        self.assertEqual("unknown", label({"on": None, "scope": "unknown", "since": None}))


class UnreadableTests(LeanonCase):
    def test_7_an_unreadable_file_is_judged_on_with_the_notice(self):
        self.broken()
        _, out = self.big_read()
        self.assertEqual("deny", self.decision(out), out)
        self.assertIn("unreadable", out.get("systemMessage", ""))
        _, out = self.bash_hook()
        self.assertIn("updatedToolOutput", (out or {}).get("hookSpecificOutput", {}), out)
        self.assertIn("unknown", out.get("systemMessage", ""))
        for mode in ("stop", "handback"):
            with self.subTest(mode=mode):
                _, out = self.return_hook(mode, body(40), agent="a" + mode)
                self.assertIn(self.decision(out), ("block", "deny"), out)
                self.assertIn("lean state unreadable", out.get("systemMessage", ""))
                self.assertTrue((self.root / "returns" / SID / f"a{mode}-1.md").is_file(), "saved as before")
        proc, out = self.prompt_hook()
        self.assertIn("additionalContext", (out or {}).get("hookSpecificOutput", {}), out)
        self.assertIn("lean state unreadable", proc.stderr)


class SessionScopeTests(LeanonCase):
    def test_8_session_on_writes_only_where_the_project_is_off(self):
        self.lean_off()
        st = devenv_state.lean_set(True, str(self.proj), session_id=SID, root=self.root)
        self.assertEqual((True, "session"), (st["on"], st["scope"]))
        self.assertIn(SID, json.loads(self.state.read_text(encoding="utf-8"))["sessions"])
        self.state.unlink()  # on (default): nothing is written
        st = devenv_state.lean_set(True, str(self.proj), session_id=SID, root=self.root)
        self.assertEqual((True, "default"), (st["on"], st["scope"]))
        self.assertIn("already on", st.get("note", ""))
        self.assertFalse(self.state.exists())
        devenv_state.lean_set(True, str(self.proj), root=self.root)  # recorded on: nothing is written either
        before = self.state.read_bytes()
        proc = subprocess.run([sys.executable, str(SCRIPTS / "devenv_state.py"), "lean", "on", "--cwd",
                               str(self.proj), "--session", SID, "--root", str(self.root)], capture_output=True,
                              text=True, encoding="utf-8", env=self.env(), timeout=TIMEOUT)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("already on", json.loads(proc.stdout)["note"])
        self.assertEqual(before, self.state.read_bytes())


if __name__ == "__main__":
    unittest.main()
