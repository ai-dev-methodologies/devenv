"""Tests for scripts/improve_find.py: one command counts from the session records where the hooks stopped a session.

Every run uses a temporary HOME holding made-up transcripts. The refusal, block and send-back texts in them are not
written by hand where a hook can give them: the hooks are run and their answers are put into the records, so a change of
a hook's wording breaks these tests.
"""
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "improve_find.py"
AGENTS = ROOT / "baseline" / "files" / "agents"
sys.path.insert(0, str(ROOT / "tests"))

import test_hook_agent as gate  # noqa: E402  the gate's sandbox values; its test classes are not imported

SID = "00000000-0000-4000-8000-00000000f1a1"
TS = "2026-01-02T03:04:05.000Z"
WINDOW = ("--since", "2026-01-01", "--until", "2026-01-31")
HERE_TOP = "/work/demo-here"
HERE = "-work-demo-here"
OTHER = "-work-other"
IMPLEMENTER, REVIEWER = "executor" + "-high", "reviewer" + "-high"  # the bundle's names, joined for the public scan
POSIX = os.name == "posix"
LOCKABLE = POSIX and os.geteuid() != 0  # root reads a file whatever its mode says
ROW = re.compile(r"^(refused|blocked|sent back|error) +(\S.*?)  +(\d+) +(\d+) +(\d+) +(\d+) +(\d+)$")
CLEARED = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSION_ID", "DEVENV_USAGE_LOG", "DEVENV_USAGE_CALLER",
           "PYTHONDONTWRITEBYTECODE")
# A `git` that notes what it was asked and passes it on; FAKE_TOP stands for the toplevel of the folder the command is
# called from, which is the only call made without `-C`.
SHIM = """#!/bin/sh
printf '%s\\n' "$*" >> "$GIT_LOG"
if [ -n "$FAKE_TOP" ] && [ "$1" = rev-parse ] && [ "$2" = --show-toplevel ]; then echo "$FAKE_TOP"; exit 0; fi
exec "$REAL_GIT" "$@"
"""


# --- records ------------------------------------------------------------------------------------------------------
def use(call, name="Bash", tool_input=None, ts=TS, cwd=None, side=False):
    return {"type": "assistant", "timestamp": ts, "cwd": cwd, "isSidechain": side, "message": {
        "role": "assistant", "content": [{"type": "tool_use", "id": call, "name": name,
                                          "input": {"command": "true"} if tool_input is None else tool_input}]}}


def result(call, text, ts=TS, error=True):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": call, "content": text, "is_error": error}]}}


def blocked(event, text, ts=TS, call="toolu_block"):
    return {"type": "attachment", "timestamp": ts, "attachment": {
        "type": "hook_blocking_error", "hookEvent": event, "hookName": event, "toolUseID": call,
        "blockingError": {"blockingError": text, "command": "hook"}}}


def stopped(ts=TS):
    return {"type": "system", "subtype": "stop_hook_summary", "timestamp": ts}


def said(text, ts=TS):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.projects = self.home / ".claude" / "projects"
        self.work = self.tmp / "work"
        self.repo = self.tmp / "proj"
        for folder in (self.home, self.work, self.repo):
            folder.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, capture_output=True)
        self.bin = self.tmp / "bin"
        self.gitlog = self.tmp / "git.log"

    def env(self, home=None, **extra):
        env = {k: v for k, v in os.environ.items() if k not in CLEARED}
        env.update(HOME=str(home or self.home), USERPROFILE=str(home or self.home), PYTHONIOENCODING="utf-8", **extra)
        return env

    def shim(self, top=HERE_TOP):
        """The environment with the `git` of SHIM first on PATH."""
        self.bin.mkdir(exist_ok=True)
        path = self.bin / "git"
        path.write_text(SHIM, encoding="utf-8")
        path.chmod(0o755)
        return {"PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""), "GIT_LOG": str(self.gitlog),
                "REAL_GIT": shutil.which("git"), "FAKE_TOP": top}

    def transcript(self, records, project=OTHER, sid=SID):
        path = self.projects / project / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        return path

    def sub(self, records, project=OTHER, sid=SID, agent="a1", kind=IMPLEMENTER):
        path = self.projects / project / sid / "subagents" / f"agent-{agent}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        path.with_suffix(".meta.json").write_text(json.dumps({"agentType": kind}), encoding="utf-8")
        return path

    def find(self, *args, script=SCRIPT, cwd=None, window=WINDOW, **env):
        proc = subprocess.run([sys.executable, str(script), *window, *args], capture_output=True, text=True,
                              encoding="utf-8", env=self.env(**env), cwd=str(cwd or self.work), timeout=120,
                              stdin=subprocess.DEVNULL)
        return proc

    def report(self, *args, **kw):
        proc = self.find(*args, **kw)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    @staticmethod
    def rows(out):
        found = {}
        for line in out.splitlines():
            m = ROW.match(line)
            if m:
                found[(m.group(1), m.group(2))] = tuple(int(m.group(i)) for i in range(3, 8))
        return found

    def counts(self, out):
        """(signal, kind) -> (here main, here sub, others main, others sub)."""
        return {key: value[:4] for key, value in self.rows(out).items()}

    def rate(self, out, label):
        line = next(ln for ln in out.splitlines() if ln.startswith(label + "  "))
        return line[len(label):].split()

    def line(self, out, start):
        return next(ln for ln in out.splitlines() if ln.startswith(start))


class HookTexts(Case):
    """The texts the hooks give, asked in a HOME of their own so nothing of it reaches the records under test."""

    def setUp(self):
        super().setUp()
        self.hookhome = self.tmp / "hookhome"
        (self.hookhome / ".claude" / "agents").mkdir(parents=True)
        for name in (IMPLEMENTER, REVIEWER):
            shutil.copy(AGENTS / f"{name}.md", self.hookhome / ".claude" / "agents")

    def hook(self, script, data, *args, home=None, env=None):
        proc = subprocess.run([sys.executable, str(SCRIPTS / f"{script}.py"), *args], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=str(self.tmp),
                              env=self.env(home or self.hookhome, **(env or {})))
        self.assertTrue(proc.stdout.strip(), (script, proc.returncode, proc.stderr))
        return json.loads(proc.stdout)

    def refusal(self, tool, tool_input, agent=False):
        data = {"tool_name": tool, "tool_input": tool_input, "cwd": str(self.repo), "session_id": SID,
                "transcript_path": str(self.tmp / "t.jsonl"), "permission_mode": "default"}
        if agent:
            data.update(agent_id="a1", agent_type=IMPLEMENTER)
        out = self.hook("hook_read", data, "--root", str(self.hookhome / ".claude"))
        return f"PreToolUse:{tool} hook error: [python hook_read.py]: " + \
            out["hookSpecificOutput"]["permissionDecisionReason"]

    def background_refusal(self):
        return self.refusal("Bash", {"command": "echo hi", "run_in_background": True}, agent=True)

    def agent_refusal(self):
        claude = self.tmp / "gate"
        (claude / "state").mkdir(parents=True)
        (claude / "agents").mkdir()
        (claude / "state" / "devenv-baseline.json").write_text(
            json.dumps({"version": "x", "consent": True, "groups": [gate.GROUP]}), encoding="utf-8")
        (claude / "agents" / "pinned.md").write_text(gate.definition("pinned", "opus", "xhigh"), encoding="utf-8")
        data = {"session_id": SID, "cwd": str(self.repo), "hook_event_name": "PreToolUse", "tool_name": "Agent",
                "tool_use_id": "t1", "tool_input": {"description": "d", "prompt": "p", "subagent_type": "pinned",
                                                    "model": "sonnet"}}
        out = self.hook("hook_agent", data, "--root", str(claude))
        return "PreToolUse:Agent hook error: [python hook_agent.py]: " + \
            out["hookSpecificOutput"]["permissionDecisionReason"]

    # --- stop blocks ------------------------------------------------------------------------------------------
    def stop_home(self, name):
        """A HOME of one session with its lane folder and a git project; returns (home, proj, transcript, subagents)."""
        home = self.tmp / name
        proj = self.tmp / (name + "-proj")
        proj.mkdir()
        subprocess.run(["git", "init", "-q", str(proj)], check=True, capture_output=True)
        folder = home / ".claude" / "projects" / "-proj"
        subagents = folder / SID / "subagents"
        subagents.mkdir(parents=True)
        transcript = folder / f"{SID}.jsonl"
        transcript.write_text("", encoding="utf-8")
        return home, proj, transcript, subagents

    def stop(self, home, proj, transcript, last, tasks=()):
        data = {"session_id": SID, "transcript_path": str(transcript), "cwd": str(proj), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": last, "background_tasks": list(tasks)}
        turn = [said("go on"), {"type": "assistant", "message": {"role": "assistant",
                                                               "content": [{"type": "text", "text": last}]}}]
        transcript.write_text("".join(json.dumps(r) + "\n" for r in turn), encoding="utf-8")
        out = self.hook("hook_context", data, "--root", str(home / ".claude" / "state"), home=home)
        self.assertEqual("block", out.get("decision"), out)
        return out["reason"]

    @staticmethod
    def lane(subagents, agent, finished):
        meta = {"agentType": "worker", "description": "a lane", "requestShape": "background", "spawnDepth": 1}
        records = [{"type": "user", "isSidechain": True, "timestamp": TS, "message": {"role": "user",
                                                                                   "content": "Work."}}]
        if finished:
            meta["finished"] = True
            records.append({"type": "assistant", "isSidechain": True, "timestamp": TS, "message": {
                "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}})
        (subagents / f"agent-{agent}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records),
                                                        encoding="utf-8")
        (subagents / f"agent-{agent}.meta.json").write_text(json.dumps(meta), encoding="utf-8")

    HAND_TABLE = "| lane | state | blocker |\n|---|---|---|\n| one | run | none |"
    SHELL = {"id": "bsdvcikyj", "type": "shell", "status": "running", "command": "sleep 900"}

    def lane_block(self):
        """returned-lane, waiting-row, close-line and table-end-line in one stop."""
        home, proj, transcript, subagents = self.stop_home("lanes")
        aid = "a1111111111111111"
        self.lane(subagents, aid, finished=False)
        env = self.env(home, CLAUDE_CODE_SESSION_ID=SID)
        add = subprocess.run([sys.executable, str(SCRIPTS / "lane_ledger.py"), "add", "w1", "--blocker", "lane",
                              "--evidence", aid], capture_output=True, text=True, env=env, cwd=str(proj), timeout=60)
        self.assertEqual(0, add.returncode, add.stdout + add.stderr)
        self.lane(subagents, aid, finished=True)
        return self.stop(home, proj, transcript, "lane-close: done nosuchlane\n" + self.HAND_TABLE)

    def idle_block(self):
        home, proj, transcript, _ = self.stop_home("idle")
        return self.stop(home, proj, transcript, self.HAND_TABLE, tasks=[self.SHELL])

    def context_block(self):
        home, proj, transcript, _ = self.stop_home("context")
        transcript.write_text(json.dumps({"type": "assistant", "message": {
            "model": "claude-opus-5-5", "role": "assistant", "content": [{"type": "text", "text": "x"}],
            "usage": {"input_tokens": 960000, "output_tokens": 1}}}) + "\n", encoding="utf-8")
        data = {"session_id": SID, "transcript_path": str(transcript), "cwd": str(proj), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": "x"}
        out = self.hook("hook_context", data, "--root", str(home / ".claude" / "state"), home=home)
        return out["reason"]

    def evidence_block(self):
        """An evidence change and a refused close line in one block. (The first stop of the two blocks above also
        holds an evidence change: their sessions have no seal yet.)"""
        home, proj, transcript, _ = self.stop_home("evidence")
        data = {"session_id": SID, "transcript_path": str(transcript), "cwd": str(proj), "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": "x"}
        transcript.write_text("", encoding="utf-8")
        subprocess.run([sys.executable, str(SCRIPTS / "hook_context.py"), "--root", str(home / ".claude" / "state")],
                       input=json.dumps(data), capture_output=True, text=True, env=self.env(home), timeout=60)
        (home / ".claude" / "devenv.local.md").write_text("## baseline-skip\n- file: rules/x.md\n",
                                                          encoding="utf-8")
        return self.stop(home, proj, transcript, "lane-close: done nosuchlane")

    # --- send-backs -------------------------------------------------------------------------------------------
    CLOSING = "Key decision and why: none\nOrder wrong or better way: none"

    def send_back(self, text, agent_type=IMPLEMENTER):
        data = {"session_id": SID, "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.repo),
                "hook_event_name": "SubagentStop", "stop_hook_active": False, "agent_id": "a1111111111111111",
                "agent_type": agent_type, "last_assistant_message": text, "background_tasks": []}
        out = self.hook("hook_return", data, "stop", "--root", str(self.hookhome / "state"))
        self.assertEqual("block", out.get("decision"), out)
        return out["reason"]

    def send_backs(self):
        long = "\n".join(f"line {i}" for i in range(200))
        verdict = self.repo / "plan-review-verdict.md"
        verdict.write_text("Additional instructions received: 0\nH 1 · M 0 · L 0\n{H, a, no field}\n",
                           encoding="utf-8")
        return {
            "length": self.send_back(long + "\n(ran)"),
            "mark": self.send_back("all fine"),
            "length+mark": self.send_back(long),
            "pointer-many": self.send_back("x (ran)\nreturn file: a\nreturn file: b"),
            "pointer-path": self.send_back("x (ran)\nreturn file: /nonexistent/zz"),
            "evidence": self.send_back(f"Additional instructions received: 0\nH 1 · M 0 · L 0\n{verdict}\n"
                                       f"{self.CLOSING}", REVIEWER),
        }


@unittest.skipUnless(POSIX, "the git stand-in is a shell script")
class SignalTests(HookTexts):
    """(a) each signal goes to its kind and column."""

    def test_a_refusals_commands_and_columns(self):
        background = self.background_refusal()
        old = [use("t1", tool_input={"command": "echo hi", "run_in_background": True}), result("t1", background)]
        self.sub(old, project=HERE, agent="a1")
        self.sub(old, project=OTHER, agent="a2")
        errors = []
        for n, command in enumerate((
                "python /x/scripts/doctor.py dev status",
                '"py" ~/.claude/scripts/devenv_engine.py lanes table',
                "python devenv_engine.py --gate publish-check",
                "python devenv_engine.py zqunknownword",
                "python /x/scripts/notours.py")):
            errors += [use(f"c{n}", tool_input={"command": command}), result(f"c{n}", "Exit code 2\nno")]
        self.transcript(errors, project=HERE)
        out = self.report(**self.shim())
        counts = self.counts(out)
        self.assertEqual((0, 1, 0, 1), counts[("refused", "guard 20 by design")], out)
        for name in ("doctor", "lane_ledger", "publish_check", "entry"):
            self.assertEqual((1, 0, 0, 0), counts[("error", name)], out)
        self.assertNotIn(("error", "notours"), counts)
        self.assertIn("engine commands ended in error 4", out)

    def test_a_stop_blocks_name_every_reason_and_count_once(self):
        texts = [self.context_block(), self.lane_block(), self.idle_block(), self.evidence_block(),
                 "Old wording of a block nobody can name now"]
        records = [stopped()]
        for n, text in enumerate(texts):
            records += [blocked("Stop", text, call=f"s{n}"), stopped()]
        self.transcript(records, project=HERE)
        self.transcript(records[:3], project=OTHER)
        out = self.report(**self.shim())
        counts = self.counts(out)
        here = {kind: value[0] for (signal, kind), value in counts.items() if signal == "blocked"}
        self.assertEqual({"context by design": 1, "returned-lane": 1, "waiting-row": 1, "main-idle": 1,
                          "close-line": 2, "table-end-line": 2, "evidence": 3, "other": 1}, here, out)
        self.assertEqual(1, counts[("blocked", "context by design")][2], out)
        self.assertIn("stops 8, blocked 6", out)  # one stop with two reasons is one block
        self.assertEqual(["0.83", "-", "0.50", "-"], self.rate(out, "blocked per stop"))

    def test_a_send_backs_name_every_reason_and_count_once(self):
        texts = self.send_backs()
        texts["other"] = "[devenv return length hook] an old rule said no"
        records = [blocked("SubagentStop", text, call=f"r{n}") for n, text in enumerate(texts.values())]
        self.sub(records, project=HERE, agent="a1")
        self.sub([use("t1")], project=HERE, agent="a2")
        out = self.report(**self.shim())
        here = {kind: value[1] for (signal, kind), value in self.counts(out).items() if signal == "sent back"}
        self.assertEqual({"length": 2, "mark": 2, "pointer": 2, "evidence field": 1, "other": 1}, here, out)
        self.assertIn("sent back 7", out)
        self.assertEqual(["-", "3.50", "-", "-"], self.rate(out, "sent back per subagent"))


class AskTests(HookTexts):
    """(b) an old refusal is asked again."""

    def records(self):
        background = self.background_refusal()
        transcript_write = self.refusal("Bash", {"command": "echo x >> ~/.claude/projects/-work-other/s.jsonl"},
                                        agent=True)
        self.transcript([use("t4", "Read", {}, cwd=str(self.repo)), result("t4", transcript_write)])
        return [
            use("t1", tool_input={"command": "echo hi"}, cwd=str(self.repo)), result("t1", background),
            use("t2", tool_input={"command": "echo hi", "run_in_background": True}, cwd=str(self.repo)),
            result("t2", background),
            use("t3", "Agent", {"subagent_type": "x"}), result("t3", self.agent_refusal()),
            use("t5", "Read", {"file_path": str(self.work / "big.txt")}, cwd=str(self.repo)),
            result("t5", background),
        ]

    def test_b_passes_still_not_asked_and_could_not_ask(self):
        self.sub(self.records())
        out = self.report()
        counts = self.counts(out)
        self.assertEqual((0, 0, 0, 2), counts[("refused", "passes now")], out)  # t1, and the Read of a small file
        self.assertEqual((0, 0, 0, 1), counts[("refused", "guard 20 by design")], out)
        self.assertEqual((0, 0, 0, 1), counts[("refused", "not asked")], out)
        self.assertEqual((0, 0, 1, 0), counts[("refused", "could not ask")], out)
        self.assertIn("refused 5: refused again if asked now 1, passes now 2, not asked 1, could not ask 1; "
                      "answers that hang on the present state 1", out)

    def test_b_no_ask_asks_nothing(self):
        self.sub(self.records())
        out = self.report("--no-ask")
        self.assertEqual((0, 0, 1, 4), self.counts(out)[("refused", "not asked")], out)
        self.assertIn("refused again if asked now -", out)
        self.assertEqual(["-"] * 4, self.rate(out, "refused again if asked now"))


class MarkerTests(HookTexts):
    """(c) no text of a record reaches the output or the pointer file."""
    MARKER = "zqxmarkerword"

    def test_c_no_record_text_leaves(self):
        word = self.MARKER
        refusal = self.background_refusal() + " " + word
        records = [use("t1", tool_input={"command": f"echo {word}", "run_in_background": True}, cwd=str(self.repo)),
                   result("t1", refusal), said(word), blocked("Stop", f"{word} stop"),
                   blocked("SubagentStop", f"{word} return"),
                   use("t2", tool_input={"command": f"python /x/scripts/doctor.py {word}"}),
                   result("t2", word), use("t3", "Read", {"file_path": word}, cwd=str(self.repo)),
                   result("t3", refusal), "not json " + word]
        path = self.sub([r for r in records if isinstance(r, dict)])
        path.write_text(path.read_text(encoding="utf-8") + records[-1] + "\n", encoding="utf-8")
        pointers = self.tmp / "pointers.json"
        proc = self.find("--pointers", str(pointers))
        self.assertEqual(0, proc.returncode, proc.stderr)
        for text in (proc.stdout, proc.stderr, pointers.read_text(encoding="utf-8")):
            self.assertNotIn(word, text)

    def test_c_pointer_file_holds_only_the_fields_and_is_private(self):
        path = self.sub([use("t1", tool_input={"command": "echo hi"}, cwd=str(self.repo)),
                         result("t1", self.background_refusal()), blocked("SubagentStop", "old", call="r1")])
        pointers = self.tmp / "pointers.json"
        self.report("--pointers", str(pointers))
        found = json.loads(pointers.read_text(encoding="utf-8"))
        self.assertEqual({"signal", "kinds", "answer", "side", "ts", "session", "call", "file", "line"},
                         set().union(*found))
        refused = next(r for r in found if r["signal"] == "refused")
        self.assertEqual(("passes", ["passes now"], "others/sub", SID, "t1", str(path), 2),
                         (refused["answer"], refused["kinds"], refused["side"], refused["session"], refused["call"],
                          refused["file"], refused["line"]))
        if POSIX:
            self.assertEqual(0o600, stat.S_IMODE(pointers.stat().st_mode))

    def test_c_pointer_file_is_never_overwritten_nor_put_under_claude(self):
        self.sub([use("t1")])
        taken = self.tmp / "taken.json"
        taken.write_text("keep", encoding="utf-8")
        inside = self.home / ".claude" / "state" / "p.json"
        (self.home / ".claude" / "state").mkdir()
        targets = [taken, inside, self.home / ".claude" / "p.json", self.tmp / "nofolder" / "p.json"]
        if POSIX:
            link = self.tmp / "link"
            link.symlink_to(self.home / ".claude")
            targets.append(link / "p.json")
        for target in targets:
            with self.subTest(target=str(target)):
                proc = self.find("--pointers", str(target))
                self.assertEqual(2, proc.returncode, proc.stdout)
                self.assertEqual("", proc.stdout)
                self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
                self.assertTrue(proc.stderr.startswith("improve_find: "), proc.stderr)
        self.assertEqual("keep", taken.read_text(encoding="utf-8"))
        self.assertFalse(inside.exists())
        self.assertFalse((self.home / ".claude" / "p.json").exists())


class NothingWrittenTests(HookTexts):
    """(d) the run writes nothing, runs no command of the records and asks git to read only."""
    READS = {"rev-parse", "check-ignore", "ls-files", "config", "symbolic-ref", "for-each-ref", "cat-file",
             "show-ref", "merge-base", "rev-list", "log", "diff", "status"}

    @staticmethod
    def tree(folder):
        return {str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None for p in folder.rglob("*")}

    def test_d_home_is_unchanged(self):
        made = self.work / "made.txt"
        outside = self.tmp / "outside.md"
        self.sub([
            use("t1", tool_input={"command": f"echo zq > {made}", "run_in_background": True}, cwd=str(self.repo)),
            result("t1", self.background_refusal()),
            use("t2", "Write", {"file_path": str(outside), "content": "x"}, cwd=str(self.repo)),
            result("t2", self.background_refusal()),
            use("t3", tool_input={"command": "git -C . status && echo x >> ~/.claude/state/lean.json"},
                cwd=str(self.repo)),
            result("t3", self.background_refusal()),
        ])
        (self.home / ".claude" / "state").mkdir()
        (self.home / ".claude" / "state" / "devenv-dev.json").write_text(
            '{"on": true, "since": "2026-11-10T01:02:03Z"}\n', encoding="utf-8")
        plugin = self.home / ".claude" / "plugins" / "cache" / "devenv"
        for part in ("scripts", "baseline"):
            shutil.copytree(ROOT / part, plugin / part, ignore=shutil.ignore_patterns("__pycache__"))
        before = self.tree(self.home)
        self.report(script=plugin / "scripts" / "improve_find.py", cwd=self.repo,
                    **(self.shim(top="") if POSIX else {}))
        self.assertEqual(before, self.tree(self.home))
        self.assertFalse(made.exists())
        self.assertFalse(outside.exists())
        if POSIX:
            asked = set()
            for line in self.gitlog.read_text(encoding="utf-8").splitlines():
                words = line.split()
                while words and words[0].startswith("-"):
                    words = words[2:] if words[0] in ("-C", "-c", "--git-dir", "--work-tree") else words[1:]
                asked.add(words[0])
            self.assertIn("rev-parse", asked)
            self.assertLessEqual(asked, self.READS, asked)


class ExpectedTests(HookTexts):
    """(e) what counts and what does not."""

    def refused(self, call, ts=TS):
        return [use(call, ts=ts), result(call, self.text, ts=ts)]

    def setUp(self):
        super().setUp()
        self.text = self.background_refusal()

    def test_e_outside_the_window_and_the_last_day(self):
        records = self.refused("t1", "2025-12-31T23:59:59.000Z") + self.refused("t2", "2026-01-01T00:00:00.000Z") \
            + self.refused("t3", "2026-01-31T23:59:59.000Z") + self.refused("t4", "2026-02-01T00:00:00.000Z") \
            + [stopped("2026-02-01T00:00:00.000Z"),
               blocked("Stop", "late", ts="2026-02-01T00:00:00.000Z")]
        self.transcript(records)
        out = self.report("--no-ask")
        self.assertIn("refused 2:", out)
        self.assertIn("stops 0, blocked 0", out)
        self.assertEqual(["-", "-", "1000.0", "-"], self.rate(out, "refused per 1000 Bash calls"))
        self.assertIn("records from 2026-01-01T00:00:00 to 2026-01-31T23:59:59", out)

    def test_e_exact_until(self):
        self.transcript(self.refused("t1", "2026-01-05T00:00:00.000Z") + self.refused("t2",
                                                                                    "2026-01-05T00:00:01.000Z"))
        out = self.report("--no-ask", window=("--since", "2026-01-05", "--until", "2026-01-05T00:00:00"))
        self.assertIn("refused 1:", out)

    def test_e_a_broken_line_is_counted_and_the_rest_read(self):
        path = self.transcript(self.refused("t1"))
        path.write_text(path.read_text(encoding="utf-8") + '{"type": "assist\n', encoding="utf-8")
        out = self.report("--no-ask")
        self.assertIn("unreadable lines 1", out)
        self.assertIn("refused 1:", out)

    @unittest.skipUnless(LOCKABLE, "a file cannot be made unreadable here")
    def test_e_an_unreadable_file_is_counted(self):
        self.transcript(self.refused("t1"))
        locked = self.transcript(self.refused("t2"), project="-work-locked")
        locked.chmod(0)
        out = self.report("--no-ask")
        self.assertIn("files read 1, unreadable files 1", out)
        self.assertIn("refused 1:", out)

    def test_e_main_and_sub_by_file_name_only(self):
        self.transcript([use("t1", side=True), result("t1", self.text)])
        self.sub(self.refused("t2"))
        out = self.report("--no-ask")
        self.assertEqual((0, 0, 1, 1), self.counts(out)[("refused", "not asked")], out)

    def test_e_the_same_call_twice_in_one_file_is_one(self):
        self.transcript(self.refused("t1") + self.refused("t1"))
        out = self.report("--no-ask")
        self.assertIn("refused 1:", out)
        self.assertEqual("1000.0", self.rate(out, "refused per 1000 Bash calls")[2])
        self.sub(self.refused("t1"))
        out = self.report("--no-ask")
        self.assertIn("refused 2:", out)

    def test_e_temporary_and_skipped_projects_are_left_out(self):
        for project in ("-private-tmp-x", "-private-var-folders-zz-T-x", "-work-skipme"):
            self.transcript(self.refused("t1"), project=project)
        self.transcript(self.refused("t1"))
        out = self.report("--no-ask", "--skip", "skipme", "--skip", "nothing-has-this")
        self.assertIn("refused 1:", out)
        self.assertIn("files read 1,", out)

    def test_e_the_rates_are_of_the_recorded_refusals(self):
        records = [use("t1", tool_input={"command": "echo hi"}, cwd=str(self.repo)), result("t1", self.text),
                   use("t2", tool_input={"command": "echo hi", "run_in_background": True}, cwd=str(self.repo)),
                   result("t2", self.text), use("t3"), use("t4")]
        self.sub(records)
        out = self.report()
        self.assertEqual("500.0", self.rate(out, "refused per 1000 Bash calls")[3])
        self.assertEqual("250.0", self.rate(out, "refused again if asked now")[3])


class EmptyAndWrongTests(Case):
    """(f) nothing to count is 0; wrong arguments and an unreadable record folder are 2, one line."""

    def test_f_empty_home(self):
        out = self.report()
        self.assertIn("files read 0, unreadable files 0, unreadable lines 0", out)
        self.assertIn("refused 0:", out)
        self.assertIn("stops 0, blocked 0; subagents 0, sent back 0; engine commands ended in error 0", out)

    def test_f_a_window_without_signals_and_the_default_window(self):
        self.transcript([use("t1"), stopped()])
        self.assertIn("refused 0:", self.report(window=()))
        self.assertIn("stops 1, blocked 0", self.report())
        self.assertIn("files read 0,", self.report(window=("--since", "2040-01-01", "--until", "2040-01-02")))

    def assert_refused(self, proc):
        self.assertEqual(2, proc.returncode, proc.stdout)
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertTrue(proc.stderr.startswith("improve_find: "), proc.stderr)

    def test_f_wrong_arguments(self):
        for args in (("--days", "0"), ("--days", "x"), ("--since", "soon"), ("--until", "2026-01-01"),
                     ("--since", "2026-01-02", "--until", "2026-01-01"), ("--days", "1", "--since", "2026-01-01"),
                     ("--top", "0"), ("--nope",), ("--days", "999999999")):
            with self.subTest(args=args):
                self.assert_refused(self.find(*args, window=()))

    def test_f_a_record_folder_that_cannot_be_read(self):
        (self.home / ".claude").mkdir()
        self.projects.write_text("not a folder", encoding="utf-8")
        self.assert_refused(self.find())
        if LOCKABLE:
            self.projects.unlink()
            self.projects.mkdir()
            self.projects.chmod(0)
            self.addCleanup(self.projects.chmod, 0o700)
            self.assert_refused(self.find())


class SizeTests(Case):
    """(g) 30 kinds still give a report that fits."""

    def test_g_the_default_report_is_bounded_and_says_what_it_left_out(self):
        stop = ["Context is at 95% of", "Evidence files changed", "- returned lane x", "- waiting row x",
                "- main idle: x", "- close line x", "- the table x", "nothing known"]
        back = ["1-line return;", "No result line says how it was checked.",
                "More than one line starts with `return file:`", "regress:", "nothing known"]
        scripts = ["agent_def", "baseline_sync", "check_handoff", "context_budget", "cross_critic",
                   "cross_verify_run", "devenv_state", "dispatch_check", "doctor", "handoff_state", "lane_ledger",
                   "publish_check", "records", "review_exempt", "review_rounds", "rules_layer", "test_runner",
                   "run_report", "records_move", "cross_verify"]
        records = [blocked("Stop", t, call=f"s{n}") for n, t in enumerate(stop)]
        records += [blocked("SubagentStop", t, call=f"r{n}") for n, t in enumerate(back)]
        for n, name in enumerate(scripts):
            records += [use(f"c{n}", tool_input={"command": f"python /x/scripts/{name}.py"}), result(f"c{n}", "no")]
        self.transcript(records)
        out = self.report()
        self.assertLessEqual(len(out.splitlines()), 40, out)
        self.assertLessEqual(len(out), 2500, out)
        self.assertEqual(12, len(self.rows(out)), out)
        self.assertIn("rows not shown: 21 (--top)", out)  # 8 block kinds, 5 send-back kinds and 20 scripts
        self.assertIn(("blocked", "context by design"), self.rows(self.report("--top", "40")))

    def test_g_by_design_rows_stand_last(self):
        self.transcript([blocked("Stop", "Context is at 95% " + "x" * 4000, call="s1"),
                         blocked("Stop", "- close line x", call="s2")])
        keys = list(self.rows(self.report()))
        self.assertEqual([("blocked", "close-line"), ("blocked", "context by design")], keys)


class DocumentTests(unittest.TestCase):
    def test_h_every_by_design_sentence_is_in_its_document(self):
        spec = importlib.util.spec_from_file_location("improve_find_for_docs", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        flag = sys.dont_write_bytecode
        try:
            spec.loader.exec_module(module)
        finally:
            sys.dont_write_bytecode = flag
        self.assertEqual({("refused", "guard 0"), ("refused", "guard 20"), ("blocked", "context")},
                         set(module.BY_DESIGN))
        for (_, name), (document, sentence) in module.BY_DESIGN.items():
            with self.subTest(name=name):
                self.assertIn(sentence, (ROOT / document).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
