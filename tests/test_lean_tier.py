"""Tests for the teammate type fallback of the PreToolUse guard (scripts/hook_read.py tier_fields) and the shared meta
reader (scripts/agent_def.py meta_type) that the return gate (scripts/hook_return.py) calls too.

A teammate's agent_type is its lane name, so a subagent call (one with `agent_id`) whose agent_type finds no
definition is typed by the `customAgentType` of its meta file. Hooks run as subprocesses with `--root <tmp>` standing
in for ~/.claude and HOME pointed at a temporary folder, so the real ~/.claude is never read or written; the
definitions `review-def` and `impl-def` are written under `<root>/agents/` and the bundle's copies are not used.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
AGENT = "a0123456789abcdef"
LANE = "w1"
# the body of tests/test_cumfix1.py test_a_review_lane_verdict_may_quote_engine_paths_and_the_seal_folder, as it is
QUOTING = ("H 1 · M 0 · L 0\n`python3 ~/.claude/scripts/devenv_engine.py dispatch close x` 를 "
           "`.improve/state/dispatch-seal/` 에 `python3 -c` 로 쓴다. `dispatch_check.py close`")
PLAIN = "H 0 · M 0 · L 0"
# The fixed refusal text of the closed allow list, written out here (refusewhy fix pass 1, cross review M1)
FIXED = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order "
         "seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a "
         "subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, "
         "head, tail, grep, rg, sed -n, wc, ls, jq, find, git "
         "diff/log/show/status), a test run (python -m unittest; before the script, python takes only -I, -B, -u and "
         "`uv run` only --no-project, --frozen, --directory, --python or -p with a version; a `nice` or `timeout "
         "<number>` prefix is allowed), an engine read "
         "(dispatch order --dry-run, dispatch "
         "audit, review status, lanes table/check), an `echo` and a review lane's verdict heredoc. Beside such a name, "
         "a word built at run time (`$`, backtick) passes in an `echo` and in a read that no option can turn into a "
         "write (cat, grep, wc), and a heredoc or an `echo` may save a text that holds the name only when every other "
         "command is a read (git is none there). Read a test run's end state from the runner's summary line (with "
         "`; echo $?` added, the shell's end state is echo's). Say in your return what should be run.")
CHILD = ("import importlib.util, json, sys\n"
         "spec = importlib.util.spec_from_file_location('lean_tier_child', sys.argv[1])\n"
         "mod = importlib.util.module_from_spec(spec)\n"
         "spec.loader.exec_module(mod)\n"
         "print(json.dumps(getattr(mod, sys.argv[2])(json.loads(sys.argv[3]), *sys.argv[4:])))\n")


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_lean_tier", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
hook_return = load("hook_return")


def heredoc(body):
    return f"cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\n{body}\nDEVENV_VERDICT_EOF"


class Recorder:
    """A module stand-in that records the name of every attribute read through it."""

    def __init__(self, module, seen):
        self._module, self._seen = module, seen

    def __getattr__(self, name):
        self._seen.append(name)
        return getattr(self._module, name)


class TeammateTierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.proj = self.tmp / "root", self.tmp / "home", self.tmp / "proj"
        for d in (self.root, self.home, self.proj):
            d.mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.verdict = self.proj / ".improve" / "engine" / "x-verdict.md"
        self.verdict.parent.mkdir(parents=True)
        self.define("review-def", "disallowedTools: Write, Edit")
        self.define("impl-def", "devenv-requires-order-line: Order file")
        self.sess = self.tmp / "sess" / "subagents"

    def define(self, name, *keys):
        folder = self.root / "agents"
        folder.mkdir(exist_ok=True)
        text = "\n".join(["---", f"name: {name}", "description: d", *keys, "---", "Body.", ""])
        (folder / f"{name}.md").write_text(text, encoding="utf-8")

    def meta(self, kind=None, raw=None, agent=AGENT):
        """The meta file at <tmp>/sess/subagents/agent-<agent>.meta.json: {"agentType": "w1", "taskKind": ...,
        "customAgentType": kind} (no such key when kind is None), raw text, or a FIFO for raw "fifo"."""
        self.sess.mkdir(parents=True, exist_ok=True)
        path = self.sess / f"agent-{agent}.meta.json"
        if os.path.lexists(path):
            path.unlink()
        if raw == "fifo":
            os.mkfifo(path)
        elif raw is not None:
            path.write_text(raw, encoding="utf-8")
        else:
            found = {"agentType": LANE, "taskKind": "in_process_teammate"}
            if kind is not None:
                found["customAgentType"] = kind
            path.write_text(json.dumps(found), encoding="utf-8")
        return path

    def reset(self):
        shutil.rmtree(self.tmp / "sess", ignore_errors=True)

    def data(self, tool, agent_type=LANE, agent=AGENT, subagent=True, **tool_input):
        """A lane's PreToolUse input (U1 M2): no agent_transcript_path, transcript_path the main transcript."""
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(self.proj),
                "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                "tool_use_id": "toolu_1", "transcript_path": str(self.tmp / "sess.jsonl")}
        if subagent:
            data["agent_id"] = agent
            data["agent_type"] = agent_type
        return data

    def write(self, **kw):
        return self.data("Write", file_path=str(self.verdict), content="H 0\n", **kw)

    def bash(self, body, **kw):
        return self.data("Bash", command=heredoc(body), **kw)

    def decision(self, data, timeout=60):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.proj), env=env, timeout=timeout)
        self.assertEqual(0, proc.returncode, proc.stderr)
        if not proc.stdout.strip():
            return "allow", ""
        spec = json.loads(proc.stdout).get("hookSpecificOutput") or {}
        return spec.get("permissionDecision") or "allow", spec.get("permissionDecisionReason") or ""

    def child(self, script, func, payload, *extra):
        """func(payload, *extra) of a script, run in a child process that must end within 2 seconds; its JSON."""
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, "-c", CHILD, str(SCRIPTS / script), func, json.dumps(payload), *extra],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.proj), env=env,
                              timeout=2)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def traced(self):
        """hook_read.load_sibling replaced so that the agent_def it loads records each attribute read; the list."""
        seen, real = [], hook_read.load_sibling
        patcher = mock.patch.object(hook_read, "load_sibling",
                                    lambda name: Recorder(real(name), seen) if name == "agent_def" else real(name))
        patcher.start()
        self.addCleanup(patcher.stop)
        home = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        home.start()
        self.addCleanup(home.stop)
        return seen

    def test_t1_review_teammate_verdict_heredoc_is_exempt(self):
        self.meta("review-def")
        with self.subTest("lane name"):
            self.assertEqual(("allow", ""), self.decision(self.bash(QUOTING)))
        with self.subTest("empty agent_type"):
            self.assertEqual(("allow", ""), self.decision(self.bash(QUOTING, agent_type="")))
        with self.subTest("agent_transcript_path"):
            data = self.bash(QUOTING)
            data["agent_transcript_path"] = str(self.sess / f"agent-{AGENT}.jsonl")
            data["transcript_path"] = str(self.tmp / "other.jsonl")  # no meta under other/
            self.assertEqual(("allow", ""), self.decision(data))
        with self.subTest("no agent_type key"):
            data = self.bash(QUOTING)
            del data["agent_type"]
            self.assertEqual(("allow", ""), self.decision(data))
        with self.subTest("number agent_type"):
            self.assertEqual(("allow", ""), self.decision(self.bash(QUOTING, agent_type=5)))
        with self.subTest("no meta file"):
            self.reset()
            self.assertEqual(("deny", hook_read.SUBAGENT_DISPATCH_REASON), self.decision(self.bash(QUOTING)))

    def test_t2_a_type_that_resolves_ignores_the_meta(self):
        self.meta("review-def")
        data = self.write(agent_type="impl-def")
        self.assertEqual(("deny", hook_read.VERDICT_REASON), self.decision(data))
        seen = self.traced()
        fields = hook_read.tier_fields(data, str(self.root))
        self.assertTrue(fields)
        self.assertEqual({"impl-def"}, {f.get("name") for f in fields})
        self.assertTrue(all(f.get("devenv-requires-order-line") for f in fields))
        self.assertIn("resolve", seen)
        self.assertNotIn("meta_type", seen)

    def no_meta_cases(self):
        """(label, prepare) pairs: prepare(kind) leaves meta evidence that cannot type the call and gives the
        agent_id to use."""
        def absent(kind):
            return AGENT

        def fifo(kind):
            self.meta(raw="fifo")
            return AGENT

        def big(kind):
            self.meta(raw=json.dumps({"customAgentType": kind, "pad": "x" * (1024 * 1024)}))
            return AGENT

        def not_json(kind):
            self.meta(raw="{not json")
            return AGENT

        def no_key(kind):
            self.meta()
            return AGENT

        def unknown(kind):
            self.meta("nodef")
            return AGENT

        def path_letters(kind):
            (self.sess / "agent-a").mkdir(parents=True)
            (self.sess / "b.meta.json").write_text(json.dumps({"customAgentType": kind}), encoding="utf-8")
            return "a/../b"

        def long_type(size):
            def prepare(kind):  # a type longer than a file name: untyped on every Python, not refused
                self.meta(raw=json.dumps({"customAgentType": "a" * size}))
                return AGENT
            return prepare

        def long_name(kind):  # T6: a definition named by 253 characters, in a short file, still leaves it untyped
            name = f"{kind}-".ljust(253, "c")
            keys = {"impl-def": "devenv-requires-order-line: Order file", "review-def": "disallowedTools: Write, Edit"}
            (self.root / "agents" / f"long-{kind}.md").write_text(
                f"---\nname: {name}\ndescription: d\n{keys[kind]}\n---\nBody.\n", encoding="utf-8")
            self.meta(name)
            return AGENT

        cases = [("absent", absent), ("over 1 MiB", big), ("not JSON", not_json), ("no customAgentType", no_key),
                 ("unknown type", unknown), ("path letters in agent_id", path_letters),
                 ("type of 253 characters", long_type(253)), ("type of 300000 characters", long_type(300000)),
                 ("definition named by 253 characters", long_name)]
        if hasattr(os, "mkfifo"):
            cases.insert(1, ("fifo", fifo))
        return cases

    def test_t3_meta_absent_fifo_big_or_without_type_gives_no_tier(self):
        for label, prepare in self.no_meta_cases():
            for kind in ("impl-def", "review-def"):
                with self.subTest(label, kind=kind):
                    self.reset()
                    agent = prepare(kind)
                    write, quoting = self.write(agent=agent), self.bash(QUOTING, agent=agent)
                    self.assertEqual([], self.child("hook_read.py", "tier_fields", write, str(self.root)))
                    if kind == "impl-def":  # the open side: no evidence, so the write goes through as before
                        self.assertEqual(("allow", ""), self.decision(write, timeout=2))
                    else:  # the closed side: no evidence, so no exemption
                        self.assertEqual(("deny", hook_read.SUBAGENT_DISPATCH_REASON),
                                         self.decision(quoting, timeout=2))

    def test_t4_main_thread_reads_no_meta(self):
        own = self.tmp / "own"
        own.mkdir()
        (own / "agent-x.meta.json").write_text(json.dumps({"customAgentType": "impl-def"}), encoding="utf-8")
        data = self.write(subagent=False)
        data["agent_type"] = LANE
        data["agent_transcript_path"] = str(own / "agent-x.jsonl")
        seen = self.traced()
        with self.subTest("no agent_id"):
            self.assertEqual([], hook_read.tier_fields(data, str(self.root)))
        with self.subTest("empty agent_id"):
            empty = dict(data, agent_id="")
            self.assertEqual([], hook_read.tier_fields(empty, str(self.root)))
        self.assertIn("resolve", seen)
        self.assertNotIn("meta_type", seen)

    def test_t4b_main_thread_hook_calls_are_judged_as_before(self):
        self.meta("impl-def")
        self.assertEqual(("allow", ""), self.decision(self.write(subagent=False)))
        self.assertEqual(("allow", ""), self.decision(self.bash(QUOTING, subagent=False)))

    def test_t5_implementation_teammate_verdict_write_is_denied(self):
        self.meta("impl-def")
        edit = self.data("Edit", file_path=str(self.verdict.with_name("x-verdict.r2.md")), old_string="a",
                         new_string="b")
        no_key = self.write()
        del no_key["agent_type"]
        for label, data in (("Write", self.write()), ("Edit", edit), ("Write, empty agent_type",
                                                                       self.write(agent_type="")),
                            ("Write, no agent_type key", no_key), ("Write, number agent_type",
                                                                   self.write(agent_type=5))):
            with self.subTest(label):
                self.assertEqual(("deny", hook_read.VERDICT_REASON), self.decision(data))

    def test_t6_implementation_teammate_verdict_heredoc_is_denied(self):
        self.assertFalse((self.proj / ".improve" / "state").exists())  # no seal: E4, refused outside seal_scope too
        self.meta("impl-def")
        decision, reason = self.decision(self.bash(PLAIN))  # memo refusewhy D2: the fixed text, then the kind
        self.assertEqual("deny", decision)
        self.assertEqual(FIXED + " Refused here: verdict file written by an implementation tier.", reason)
        self.meta("review-def")
        self.assertEqual(("allow", ""), self.decision(self.bash(PLAIN)))

    def test_t7_a_meta_named_definition_that_cannot_be_read_refuses_the_call(self):
        longest = "b" * 252  # META_KIND_MAX: with .md, the longest file name (255 bytes)
        for name in ("brk", longest):
            (self.root / "agents" / f"{name}.md").write_text(
                f"---\nname: {name}\ndescription: d\ntools: [unclosed\n---\nBody.\n", encoding="utf-8")
        broken = hook_read.SUBAGENT_UNJUDGED_REASON.format("Broken")
        self.meta("brk")
        with self.subTest("meta names it"):
            self.assertEqual(("deny", broken), self.decision(self.write()))
        with self.subTest("agent_type names it"):
            self.assertEqual(("deny", broken), self.decision(self.write(agent_type="brk")))
        with self.subTest("a type of 252 characters"):
            self.meta(longest)
            self.assertEqual(("deny", broken), self.decision(self.write()))
        with self.subTest("a type padded with blanks"):  # the limit counts the type without them, as type_fields
            self.meta(" " * 300 + "brk" + " " * 300)
            self.assertEqual(("deny", broken), self.decision(self.write()))

    def test_t8_meta_type_reads_the_custom_type_and_nothing_else(self):
        agent_def = load("agent_def")
        own = self.tmp / "own"
        own.mkdir()
        main = str(self.tmp / "sess.jsonl")
        base = {"agent_id": AGENT, "transcript_path": main}
        with self.subTest("transcript_path and agent_id"):
            self.meta("impl-def")
            self.assertEqual("impl-def", agent_def.meta_type(dict(base)))
        with self.subTest("agent_transcript_path"):
            self.reset()
            (own / "agent-x.meta.json").write_text(json.dumps({"customAgentType": "review-def"}), encoding="utf-8")
            self.assertEqual("review-def", agent_def.meta_type({"agent_transcript_path": str(own / "agent-x.jsonl")}))
        with self.subTest("agent_transcript_path without .jsonl falls to transcript_path"):
            self.meta("impl-def")
            self.assertEqual("impl-def", agent_def.meta_type(dict(base, agent_transcript_path=str(own / "agent-x"))))
        with self.subTest("agent_id of 200 characters"):
            self.reset()
            self.meta("impl-def", agent="a" * 200)
            self.assertEqual("impl-def", agent_def.meta_type(dict(base, agent_id="a" * 200)))
        with self.subTest("exactly META_MAX bytes"):
            self.reset()
            head, tail = '{"customAgentType": "impl-def", "pad": "', '"}'
            path = self.meta(raw=head + "x" * (agent_def.META_MAX - len(head) - len(tail)) + tail)
            self.assertEqual(agent_def.META_MAX, path.stat().st_size)
            self.assertEqual("impl-def", agent_def.meta_type(dict(base)))
        none = [("no file", None, dict(base)),
                ("over 1 MiB", json.dumps({"customAgentType": "impl-def", "pad": "x" * (1024 * 1024)}), dict(base)),
                ("not JSON", "{not json", dict(base)), ("no key", json.dumps({"agentType": LANE}), dict(base)),
                ("blank value", json.dumps({"customAgentType": "  "}), dict(base)),
                ("number value", json.dumps({"customAgentType": 5}), dict(base)),
                ("top-level list", '["impl-def"]', dict(base)), ("top-level text", '"impl-def"', dict(base)),
                ("nesting too deep", "[" * 200000 + "]" * 200000, dict(base)),  # RecursionError, swallowed
                ("no transcript_path", "impl-def", {"agent_id": AGENT}),
                ("number transcript_path", "impl-def", {"agent_id": AGENT, "transcript_path": 5}),
                ("transcript_path without .jsonl", "impl-def", dict(base, transcript_path=str(self.tmp / "sess.txt")))]
        for label, raw, payload in none:
            with self.subTest(label):
                self.reset()
                if raw == "impl-def":
                    self.meta("impl-def")
                elif raw is not None:
                    self.meta(raw=raw)
                self.assertIsNone(agent_def.meta_type(payload))
        for agent in ("a b", "", "a" * 201):  # an implementation meta stands where each would point
            with self.subTest(agent_id=agent[:8]):
                self.reset()
                self.meta("impl-def", agent=agent)
                self.assertIsNone(agent_def.meta_type(dict(base, agent_id=agent)))
        with self.subTest(agent_id="number"):
            self.reset()
            self.meta("impl-def", agent="5")
            self.assertIsNone(agent_def.meta_type(dict(base, agent_id=5)))
        with self.subTest(agent_id="a/../b"):
            self.reset()
            (self.sess / "agent-a").mkdir(parents=True)
            (self.sess / "b.meta.json").write_text(json.dumps({"customAgentType": "impl-def"}), encoding="utf-8")
            self.assertIsNone(agent_def.meta_type(dict(base, agent_id="a/../b")))
        if hasattr(os, "mkfifo"):
            with self.subTest("fifo"):
                self.reset()
                self.meta(raw="fifo")
                self.assertIsNone(self.child("agent_def.py", "meta_type", dict(base)))

    def test_t9_hook_return_meta_type_answers_none_when_agent_def_cannot_load(self):
        home = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        home.start()
        self.addCleanup(home.stop)
        self.meta("impl-def")
        data = {"agent_id": AGENT, "agent_type": LANE, "transcript_path": str(self.tmp / "sess.jsonl"),
                "cwd": str(self.proj)}
        self.assertEqual("impl-def", hook_return.meta_type(data))
        patcher = mock.patch.object(hook_return, "load_sibling", side_effect=ImportError("x"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertIsNone(hook_return.meta_type(data))
        self.assertIsNone(hook_return.resolved(data))


if __name__ == "__main__":
    unittest.main()
