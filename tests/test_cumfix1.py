"""Tests for the first cumulative review fix (cumfix1): the subagent guards of scripts/hook_read.py, the warning lines
and the two-layer order check of scripts/hook_agent.py, the `--log` check of scripts/test_runner.py and the order
line key of scripts/agent_def.py and the bundled definitions.

Hooks run as subprocesses with `--root <tmp>` standing in for ~/.claude and HOME pointed at a temporary folder, so
the real ~/.claude is never read or written; the pure judgements (dispatch_change and the like) are also called in
process. A subagent call carries `agent_id`. This module imports no other test module (the grade warning lines of
tests/test_grade_warn.py are read with ast).
"""
import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
ENGINE = "python3 ~/.claude/scripts/devenv_engine.py"
CHECK = "python3 scripts/dispatch_check.py"
ORDER = "/abs/.improve/engine/x-order.md"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_cumfix1", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.proj = self.tmp / "root", self.tmp / "home", self.tmp / "proj"
        for d in (self.root, self.home, self.proj):
            d.mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        (self.proj / ".improve" / "state" / "dispatch-seal").mkdir(parents=True)  # a project with seals (guard 14 scope)

    def data(self, tool, subagent=True, agent_type="general-purpose", **tool_input):
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(self.proj),
                "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                "tool_use_id": "toolu_1"}
        if subagent:
            data["agent_id"] = "a0123456789abcdef"
            data["agent_type"] = agent_type
        return data

    def run_hook(self, data, raw=None):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                              input=raw if raw is not None else json.dumps(data), capture_output=True, text=True,
                              encoding="utf-8", cwd=str(self.proj), env=env, timeout=60)

    def decision(self, data, raw=None):
        proc = self.run_hook(data, raw)
        self.assertEqual(0, proc.returncode, proc.stderr)
        if not proc.stdout.strip():
            return "allow", ""
        spec = json.loads(proc.stdout).get("hookSpecificOutput") or {}
        return spec.get("permissionDecision") or "allow", spec.get("permissionDecisionReason") or ""

    def bash(self, command, **kw):
        return self.decision(self.data("Bash", command=command, **kw))


REDIRS = (">| /tmp/o", "<<< x", "3<&0", "1>/dev/null", ">&2", "&>/dev/null", "2>&1", ">/tmp/o.txt", "> /tmp/o.txt",
          "</dev/null", "2>/dev/null", "<> /tmp/o", "&>> /tmp/o", "0<&-")


class RedirectionTests(unittest.TestCase):
    """Main decision 1 (judge H1, goal review M): a redirection anywhere in the simple command does not open guard
    7, 11 or 15, and the engine's read commands still pass."""

    def test_a_redirection_before_the_command_word_does_not_open_the_guards(self):
        for r in REDIRS:
            for cmd, check in ((f"{ENGINE} {r} dispatch order {ORDER}", hook_read.dispatch_change),
                               (f"{ENGINE} {r} dispatch order --reseal x {ORDER}", hook_read.dispatch_change),
                               (f"{ENGINE} {r} dispatch close {ORDER} --sorted . --reason x", hook_read.dispatch_change),
                               (f"{ENGINE} dispatch {r} close {ORDER}", hook_read.dispatch_change),
                               (f"{CHECK} {r} order {ORDER}", hook_read.dispatch_change),
                               (f"python3 -m dispatch_check {r} close {ORDER}", hook_read.dispatch_change),
                               (f"{ENGINE} {r} review record . v-verdict.md", hook_read.review_change),
                               (f"{ENGINE} {r} lanes add x", hook_read.lanes_change),
                               (f"{ENGINE} --gate {r} lanes done x", hook_read.lanes_change)):
                with self.subTest(cmd):
                    self.assertTrue(check(cmd))

    def test_a_word_built_at_run_time_in_the_command_place_is_refused(self):
        for cmd in (f"{ENGINE} 2>/dev/null $X order {ORDER}", f"{ENGINE} >/tmp/o \"$X\" close {ORDER}",
                    f"{ENGINE} 2>&1 `echo dispatch` close {ORDER}", f"{ENGINE} >/tmp/o d* close {ORDER}",
                    f"{ENGINE} 2>&1 dis[p]atch close {ORDER}", f"{ENGINE} 2>&1 $(echo dispatch) close {ORDER}"):
            with self.subTest(cmd):
                self.assertTrue(hook_read.dispatch_change(cmd))

    def test_reads_and_other_engine_commands_still_pass(self):
        for cmd in ("grep -n close scripts/dispatch_check.py scripts/hook_agent.py",
                    "git diff f4ed14f -- scripts/dispatch_check.py scripts/hook_read.py",
                    f"{ENGINE} doctor", f"{ENGINE} paths .", f"{ENGINE} publish-check --base x",
                    f"{ENGINE} 2>&1 dispatch audit .improve/engine", f"{ENGINE} dispatch order --dry-run {ORDER} 2>&1",
                    f"{ENGINE} 2>/dev/null dispatch order --dry-run {ORDER}", f"{ENGINE} review status .",
                    f"{ENGINE} 2>&1 review status .", f"{ENGINE} lanes table 2>&1", f"{ENGINE} >/tmp/t lanes check"):
            with self.subTest(cmd):
                self.assertFalse(hook_read.dispatch_change(cmd) or hook_read.review_change(cmd)
                                 or hook_read.lanes_change(cmd))


class HookRedirectionTests(HookCase):
    def test_the_g2_forms_are_denied_from_a_subagent_and_pass_in_the_main_session(self):
        for cmd in (f"{ENGINE} 2>&1 dispatch close {ORDER} --judged C8 --sorted . --reason x",
                    f"{ENGINE} </dev/null dispatch order --reseal r {ORDER}",
                    f"{ENGINE} 2>&1 review record . .improve/engine/demo-verdict.md",
                    f"{ENGINE} 2>/dev/null lanes add x", f"{ENGINE} >| /tmp/o dispatch order {ORDER}"):
            with self.subTest(cmd):
                self.assertEqual("deny", self.bash(cmd)[0])
                self.assertEqual("allow", self.bash(cmd, subagent=False)[0])


VERDICT = ("cat > .improve/engine/demo-verdict.md <<'DEVENV_VERDICT_EOF'\n판정: 수정 필요\nH 1 · M 0 · L 0\n"
           "`dispatch_check.py order x.md` 를 서브에이전트가 부르면 안 된다. `python3 scripts/dispatch_check.py close`\n"
           "[M] `review_rounds.py record` · `lane_ledger.py add` · import dispatch_check\nDEVENV_VERDICT_EOF")


class HeredocTests(HookCase):
    """Main decision 2 (goal review H, TD-057): a quoted-word heredoc a data reader takes is data even with backticks;
    a heredoc a shell takes is judged as commands."""

    def test_a_shell_heredoc_with_an_order_command_is_denied(self):
        for cmd in (f"bash <<'X'\n{CHECK} order {ORDER}\nX",
                    f"sh <<'X'\n{ENGINE} dispatch close {ORDER}\nX",
                    f"cat <<'X' | sh\n{ENGINE} review record . v.md\nX",
                    f"cat <<'X' | bash\n`true`\n{CHECK} close {ORDER}\nX",
                    f"sh <<EOF\n{CHECK} close {ORDER}\nEOF"):
            with self.subTest(cmd):
                self.assertTrue(hook_read.dispatch_change(cmd) or hook_read.review_change(cmd))

    def test_a_verdict_heredoc_with_backticks_and_script_names_is_data(self):
        self.assertFalse(hook_read.dispatch_change(VERDICT))
        self.assertFalse(hook_read.review_change(VERDICT))
        self.assertFalse(hook_read.lanes_change(VERDICT))
        self.assertEqual("allow", self.bash(VERDICT)[0])

    def test_an_unquoted_or_python_heredoc_body_is_not_taken_out(self):
        for cmd in (f"cat <<X\n`{CHECK} close {ORDER}`\nX",
                    f"cat > v.md <<'X'\n`a`\nX\n{CHECK} close {ORDER}"):
            with self.subTest(cmd):
                self.assertTrue(hook_read.dispatch_change(cmd))

    def test_the_target_of_a_verdict_heredoc_is_still_judged(self):
        cmd = "cat > ~/.claude/projects/-p/s.jsonl <<'X'\n`a` b\nX"
        self.assertEqual("deny", self.bash(cmd)[0])
        self.assertEqual("deny", self.bash(cmd, subagent=False)[0])


class InterpreterSealWriteTests(HookCase):
    """Main decision 11: an interpreter or a shell redirection writing into the seal folder or the state folder from a
    subagent is denied (guard 14)."""

    def test_interpreter_and_redirection_writes_are_denied_from_a_subagent(self):
        s = ".improve/state/dispatch-seal"
        for cmd in (f"python3 -c \"open('{s}/x.json','a').write('1')\"",
                    f"python3 -c \"open('{s}/x.json', 'a').write('1')\"",
                    f"python3 -c \"import json; json.dump({{}}, open('{s}/x.json','w'))\"",
                    f"node -e \"require('fs').appendFileSync('{s}/x.json','1')\"",
                    f"ruby -e \"File.write('{s}/x.json','1')\"",
                    "python3 -c \"import os; open(os.path.join('.improve','state','dispatch-seal','x.json'),'w')\"",
                    f"python3 - <<'X'\nopen('{s}/x.json','a').write('1')\nX",
                    "python3 -c \"open('.improve/state/review-rounds.tsv','a').write('x')\"",
                    "echo 1 >> .improve/state/notes.txt"):
            with self.subTest(cmd):
                decision, reason = self.bash(cmd)
                self.assertEqual("deny", decision)
                self.assertIn("dispatch-seal", reason)

    def test_reads_of_the_seal_folder_and_other_interpreter_runs_pass(self):
        for cmd in ("cat .improve/state/dispatch-seal/x.json", "ls .improve/state",
                    "python3 -c \"print(1)\"", "uv run --no-project python -m unittest discover -s tests -p test_x.py"):
            with self.subTest(cmd):
                self.assertEqual("allow", self.bash(cmd)[0])
        self.assertEqual("allow", self.bash("python3 -c \"open('.improve/state/notes.txt','a')\"", subagent=False)[0])


class TimeLimitTests(HookCase):
    """Main decision 6 (judge M6, L3): a long input is judged quickly, a subagent call the guard cannot judge in time
    or at all is denied, and a main session call keeps its old exit."""

    SLOW = ("python3 scripts/dispatch_check.py close .improve/engine/x-order.md --judged C8 # "
            + "dispatch_check.py " * 100 + "|a/" * 4000)

    def test_the_standard_input_pattern_does_not_backtrack(self):
        started = time.monotonic()
        hook_read.DISPATCH_STDIN.search(hook_read.normalized(self.SLOW))
        hook_read.DISPATCH_STDIN.search("<" * 20000 + "x")
        self.assertLess(time.monotonic() - started, 1.0)

    def test_a_long_subagent_command_is_denied_within_the_limit(self):
        started = time.monotonic()
        self.assertEqual("deny", self.bash(self.SLOW)[0])
        self.assertLess(time.monotonic() - started, 6.0)

    def test_a_judgement_past_the_limit_denies_a_subagent_and_not_the_main_session(self):
        hook = load("hook_read")
        hook.WALL_LIMIT = 0.2

        def slow(command):
            time.sleep(2)
            return False
        hook.lanes_change = slow
        data = self.data("Bash", command="ls")
        out, counters, _ = hook.judged(data, str(self.root))
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("could not be judged", out["hookSpecificOutput"]["permissionDecisionReason"])
        data = self.data("Bash", subagent=False, command="ls")
        self.assertEqual((None, None, None), hook.judged(data, str(self.root)))

    def test_an_error_in_a_subagent_guard_denies(self):
        for name in ("dispatch_change", "lanes_change", "review_change", "settings_hit"):
            hook = load("hook_read")
            setattr(hook, name, lambda *a, **k: 1 / 0)
            with self.subTest(name):
                out, _, _ = hook.judged(self.data("Bash", command="ls"), str(self.root))
                self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        with self.assertRaises(ZeroDivisionError):  # the main session: unchanged, main() exits 1
            hook.judged(self.data("Bash", subagent=False, command="ls"), str(self.root))

    def test_input_a_subagent_judgement_cannot_read_is_denied(self):
        for tool_input in ("ls", {"command": 5}, {"command": ["ls"]}, None):
            data = self.data("Bash")
            data["tool_input"] = tool_input
            with self.subTest(tool_input=tool_input):
                self.assertEqual("deny", self.decision(data)[0])
        data = self.data("Bash", subagent=False)
        data["tool_input"] = {"command": 5}
        self.assertEqual(1, self.run_hook(data).returncode)  # the main session: unchanged, the call goes ahead


class VerdictWriteTests(HookCase):
    """Main decision 12: an implementation tier (a definition with `devenv-requires-order-line`) does not write a
    verdict file; review lanes and the main session do."""

    def setUp(self):
        super().setUp()
        self.verdict = self.proj / ".improve" / "engine" / "x-verdict.md"
        self.verdict.parent.mkdir(parents=True)

    def test_an_implementation_tier_cannot_write_a_verdict(self):
        heredoc = f"cat > {self.verdict} <<'DEVENV_VERDICT_EOF'\nH 0 · M 0 · L 0\nDEVENV_VERDICT_EOF"
        for kind in ("executor" + "-high", "executor" + "-max", "executor" + "-med"):
            for data in (self.data("Write", agent_type=kind, file_path=str(self.verdict), content="H 0\n"),
                         self.data("Edit", agent_type=kind, file_path=str(self.verdict.with_name("x-verdict.r2.md")),
                                   old_string="a", new_string="b"),
                         self.data("Bash", agent_type=kind, command=heredoc),
                         self.data("Bash", agent_type=kind, command="echo x > .improve/engine/y-judge-verdict.md"),
                         self.data("Bash", agent_type=kind,
                                   command="python3 -c \"open('.improve/engine/x-verdict.md','w').write('H 0')\""),
                         self.data("Bash", agent_type=kind, command="sed -n 'w .improve/engine/x-verdict.md' /tmp/v")):
                with self.subTest(kind=kind, tool=data["tool_name"]):
                    decision, reason = self.decision(data)
                    self.assertEqual("deny", decision)
                    self.assertIn("verdict", reason)

    def test_review_lanes_and_the_main_session_write_verdicts(self):
        heredoc = f"cat > {self.verdict} <<'DEVENV_VERDICT_EOF'\nH 0 · M 0 · L 0\nDEVENV_VERDICT_EOF"
        for kind in ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max", "general-purpose"):
            with self.subTest(kind=kind):
                self.assertEqual("allow", self.decision(self.data("Bash", agent_type=kind, command=heredoc))[0])
        self.assertEqual("allow", self.decision(self.data("Bash", subagent=False, command=heredoc))[0])
        self.assertEqual("allow", self.decision(self.data("Write", subagent=False, file_path=str(self.verdict),
                                                          content="x"))[0])
        for name in ("x-return.md", "notes-verdict-old.txt"):  # not a verdict file name, or not .md
            other = self.proj / ".improve" / "engine" / name
            self.assertEqual("allow", self.decision(self.data("Write", agent_type="executor" + "-high",
                                                              file_path=str(other), content="x"))[0])
        outside = self.proj / "docs" / "x-verdict.md"  # a verdict name outside the records area
        self.assertEqual("allow", self.decision(self.data("Write", agent_type="executor" + "-high",
                                                          file_path=str(outside), content="x"))[0])


EN = "python3 ~/.claude/scripts/devenv_engine.py"
SEAL = ".improve/state/dispatch-seal"


class ClosedListTests(HookCase):
    """Main decisions 16 and 17 (review H1·H2·M, judge H1·H2·M): a subagent command that names an engine script, the
    seal or state folder or a verdict file passes only in an allowed form; the main session is judged as before. Order
    hookfalse: the name counts where it is written or run, so READ_NOW, refused until then, passes."""

    DENY = (f"{EN} dispatch $audit close /a/x-order.md", f"{EN} review $status record . v.md", f"{EN} lanes $t add x",
            f"cat /tmp/f >& {SEAL}/d.json", f"cat /tmp/f 1<> {SEAL}/d.json", f"cat /tmp/f - ->{SEAL}/d.json",
            "echo 1 >& .improve/state/review-rounds.tsv", f'xargs {EN} <<< "dispatch close /a/x-order.md"',
            f"echo dispatch close /a/x-order.md | xargs {EN}", f"xargs -a /tmp/args {EN}",
            f"python3 - dispatch close /a/x-order.md < ~/.claude/scripts/devenv_engine.py",
            f"cat ~/.claude/scripts/devenv_engine.py | python3 - dispatch close /a/x-order.md",
            "python3 - <<'X'\nimport os\nos.system('python3 scripts/dispatch_check.py close x.md')\nX",
            "cat <<'X' | python3\nimport os\nos.system('python3 scripts/dispatch_check.py close x.md')\nX",
            "python3 ~/.claude/scripts/devenv_engin?.py dispatch close /a/x-order.md",
            "python3 ~/.claude/scripts/*_engine.py dispatch close /a/x-order.md", 'python3 "$E" review record . v.md',
            "python3 scripts/dispatch_chec?.py close /a/x-order.md", f"python3 -c \"print(open('{SEAL}/x').read())\"",
            "awk 'BEGIN{print 1 > \".improve/engine/x-verdict.md\"}'", f"( uniq /tmp/v {SEAL}/x.json )",
            f"uniq /tmp/v {SEAL}/x.json & true", f"env uniq /tmp/v {SEAL}/x.json", f"PYTHONPATH=x python3 -m unittest {SEAL}",
            "git -c alias.x='!rm f' x dispatch_check.py", "git diff --output=x-verdict.md", "find . -name x -delete -path '*dispatch-seal*'",
            "rg --pre cat dispatch_check scripts", "sed -i '' s/a/b/ .improve/engine/x-verdict.md",
            f"cat /tmp/x > {SEAL}/x.json", "python3 scripts/test_runner.py --log .improve/state/run.log")
    READ_NOW = (f"( cat {SEAL}/x.json )", f"cat {SEAL}/x.json & true", f"env cat {SEAL}/x.json",
                "sed -i '' s/a/b/ scripts/dispatch_check.py")  # the last: a change of the repository's engine source
    ALLOW = (f"nice -n 10 uv run --no-project python -m unittest discover -s tests -p test_dispatch_check.py",
             f"jq . {SEAL}/x.json", "grep -n dispatch_check scripts/*.py", f"ls {SEAL} | wc -l",
             "git log --oneline -- .improve/state/", "python3 scripts/dispatch_check.py order x.md --dry-run",
             "python3 scripts/lane_ledger.py table", f"cat {SEAL}/x.json | python3 -m json.tool",
             f"{EN} 2>&1 dispatch audit .improve/engine | grep dispatch-seal",
             "cat .improve/state/review-rounds.tsv; python3 -m unittest discover -s tests -p test_x.py",
             "sed -n '1,20p' scripts/dispatch_check.py", f"{EN} review status .", f"{EN} --gate lanes check",
             "python3 tests/test_dispatch_check.py", "python3 -m py_compile scripts/dispatch_check.py",
             "python3 scripts/test_runner.py --root . --jobs 2 --log /tmp/run.log",
             f"find {SEAL} -name '*.json'", "git show HEAD:scripts/dispatch_check.py | head -5",
             "python3 /abs/scripts/dispatch_check.py --dry-run order /a/o.md > /tmp/out.txt",
             "python3 - <<'X'\n# runpy.run_path lane_ledger.py\nprint(1)\nX")

    def test_forms_outside_the_list_are_denied_from_a_subagent_and_pass_in_the_main_session(self):
        for cmd in self.DENY:
            with self.subTest(cmd):
                self.assertEqual("deny", self.bash(cmd)[0])
        for cmd in self.DENY[20:23] + ("sed -i '' s/a/b/ .improve/engine/x-verdict.md",):  # the pairs of READ_NOW
            with self.subTest(closed=cmd):
                self.assertTrue(self.bash(cmd)[1].startswith(hook_read.CLOSED_REASON))
        for cmd in self.DENY[:3] + self.DENY[7:12]:
            with self.subTest(main=cmd):
                self.assertEqual("allow", self.bash(cmd, subagent=False)[0])
        for cmd in self.DENY[3:7]:  # wrgap-u2a: spellings the old reader missed are refused in the main session too
            with self.subTest(main_refused=cmd):
                self.assertEqual("deny", self.bash(cmd, subagent=False)[0])

    def test_reads_tests_and_engine_reads_pass(self):
        for cmd in self.ALLOW + self.READ_NOW:
            with self.subTest(cmd):
                self.assertEqual("allow", self.bash(cmd)[0])
        # wrgap-u2b: a runner option before the command word, and the text spells the seal folder (the name rule)
        self.assertEqual("deny", self.bash("uv run --no-project python -m unittest discover -s tests -p test_x.py -k dispatch-seal")[0])

    def test_a_review_lane_verdict_may_quote_engine_paths_and_the_seal_folder(self):
        body = ("H 1 · M 0 · L 0\n`python3 ~/.claude/scripts/devenv_engine.py dispatch close x` 를 "
                "`.improve/state/dispatch-seal/` 에 `python3 -c` 로 쓴다. `dispatch_check.py close`")
        for name in ("x-verdict.md", "x-judge-verdict.md", "x-verdict.r2.md"):
            cmd = f"cat > .improve/engine/{name} <<'DEVENV_VERDICT_EOF'\n{body}\nDEVENV_VERDICT_EOF"
            with self.subTest(name):
                self.assertEqual("allow", self.bash(cmd, agent_type="reviewer" + "-high")[0])
                self.assertEqual("deny", self.bash(cmd, agent_type="executor" + "-med")[0])
        extra = f"cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\n{body}\nDEVENV_VERDICT_EOF\n{EN} lanes add x"
        self.assertEqual("deny", self.bash(extra, agent_type="reviewer" + "-high")[0])


class RefusalReasonTests(unittest.TestCase):
    """Decision 18 (review M): a refused order check's reason, which the model sees, carries no control or format
    character."""

    def test_lines_with_control_or_format_characters_are_left_out(self):
        hook = load("hook_agent")
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "s.py"
            stub.write_text("print('WARNING: x\\x1b[2K[devenv] fake'); print('order: a\\u202e'); print('order: real "
                            "failure'); raise SystemExit(6)\n", encoding="utf-8")
            order = Path(tmp) / "o.md"
            order.write_text("x\n", encoding="utf-8")
            reason = hook.run_checks([("user", "f", f"{sys.executable} {stub}")], order, Path(tmp))
        self.assertIn("order: real failure", reason)
        self.assertFalse(any(unicodedata.category(c) in ("Cc", "Cf") for c in reason))
        self.assertNotIn("fake", reason)


TIER_GROUP_SOURCE = ROOT / "scripts" / "baseline_sync.py"


def tier_group():
    spec = importlib.util.spec_from_file_location("baseline_sync_cumfix1", TIER_GROUP_SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _, groups = module.read_manifest(ROOT / "baseline")
    return next(g for t, g in groups.items() if t.startswith("agents/"))


def grade_lines():
    """W4 as tests/test_grade_warn.py pins it against dispatch_check's output (read with ast); gradeplan G3 took W1
    to W3 out."""
    tree = ast.parse((ROOT / "tests" / "test_grade_warn.py").read_text(encoding="utf-8"))
    found = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
             if isinstance(t, ast.Name) and t.id in ("W1", "W2", "W3", "W4")}
    return tuple(found[k] for k in ("W4",))


class AgentGateCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.proj = self.tmp / "claude", self.tmp / "proj"
        (self.root / "state").mkdir(parents=True)
        (self.root / "state" / "devenv-baseline.json").write_text(
            json.dumps({"version": "x", "consent": True, "groups": [tier_group()]}), encoding="utf-8")
        (self.proj / ".claude").mkdir(parents=True)
        (self.tmp / "home").mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)

    def call(self, order):
        data = {"session_id": "00000000-0000-4000-8000-0000000000aa", "cwd": str(self.proj),
                "hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "toolu_1",
                "tool_input": {"description": "d", "prompt": f"Order file: {order}\n",
                               "subagent_type": "general-purpose", "model": "sonnet", "effort": "high"}}
        env = dict(os.environ, HOME=str(self.tmp / "home"), USERPROFILE=str(self.tmp / "home"))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_agent.py"), "--root", str(self.root)],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.proj), env=env, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def order(self):
        path = self.tmp / "order.md"
        path.write_text("x\n", encoding="utf-8")
        return path


class WarningLineTests(AgentGateCase):
    """Main decision 3 (judge M1, goal review M and r2 L): only the engine's fixed grade lines reach the model."""

    def stub(self, lines):
        stub = self.tmp / "stub.py"
        stub.write_text("".join(f"print({ln!r})\n" for ln in lines), encoding="utf-8")
        (self.root / "devenv.local.md").write_text(f"## dispatch-check\ncommand: {sys.executable} {stub}\n",
                                                   encoding="utf-8")

    def context(self):
        return ((self.call(self.order()) or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""

    def test_the_gate_holds_the_same_four_lines_the_order_check_prints(self):
        self.assertEqual(grade_lines(), load("hook_agent").GRADE_WARNINGS)

    def test_fixed_lines_pass_and_any_other_line_does_not(self):
        w = grade_lines() + ("grade: proposed \u2461 (1 code path) \u00b7 header \u2461",)  # gradeplan G5: the grade line
        self.stub([w[1], "WARNING: x\x1b[2K[devenv] fake notice\u200b\u202e", "WARNING: first fact",
                   w[0] + " (C-49)", "WARNING: grade warnings skipped (OSError)",
                   "WARNING: grade warnings skipped (Os Error)", "WARNING: grade warnings skipped (x\u202e)",
                   w[1] + "\u200b", w[0]])
        ctx = self.context()
        self.assertEqual([w[1], "WARNING: grade warnings skipped (OSError)", w[0]], ctx.split("\n"))
        self.assertFalse(any(unicodedata.category(c) in ("Cc", "Cf") for c in ctx.replace("\n", "")))

    def test_at_most_ten_lines_reach_the_model(self):
        self.stub([f"WARNING: grade warnings skipped (E{i})" for i in range(12)])
        self.assertEqual([f"WARNING: grade warnings skipped (E{i})" for i in range(10)], self.context().split("\n"))


COUNT_STUB = ("import os, sys\n"
              "here = os.path.dirname(os.path.abspath(__file__))\n"
              "with open(os.path.join(here, 'count-' + os.path.basename(__file__)), 'a') as f:\n"
              "    f.write(' '.join(sys.argv[1:-1]) + '\\n')\n")


class TwoLayerTests(AgentGateCase):
    """Main decision 4 (xhigh M): the same order check in both layers runs once, the user layer's."""

    def fake(self, name):
        (self.tmp / "fakes").mkdir(exist_ok=True)
        path = self.tmp / "fakes" / name
        path.write_text(COUNT_STUB, encoding="utf-8")
        return path

    def runs(self, name):
        count = self.tmp / "fakes" / f"count-{name}"
        return count.read_text(encoding="utf-8").splitlines() if count.is_file() else []

    def layers(self, user, project):
        (self.root / "devenv.local.md").write_text(f"## dispatch-check\ncommand: {user}\n", encoding="utf-8")
        (self.proj / ".claude" / "devenv.local.md").write_text(f"## dispatch-check\ncommand: {project}\n",
                                                               encoding="utf-8")

    def test_the_entry_and_module_forms_of_one_order_check_run_once(self):
        engine, check = self.fake("devenv_engine.py"), self.fake("dispatch_check.py")
        for user, project in ((f"{sys.executable} {engine} dispatch order", f"{sys.executable} {engine} dispatch order"),
                              (f"{sys.executable} {engine} dispatch order", f"{sys.executable} {check} order"),
                              (f"{sys.executable} {check} order", f"uv run python {engine} --gate dispatch order")):
            for f in (self.tmp / "fakes").glob("count-*"):
                f.unlink()
            self.layers(user, project)
            with self.subTest(user=user, project=project):
                self.assertIsNone(self.call(self.order()))
                self.assertEqual(1, len(self.runs("devenv_engine.py")) + len(self.runs("dispatch_check.py")))
                ran = "devenv_engine.py" if "devenv_engine" in user else "dispatch_check.py"
                self.assertEqual(1, len(self.runs(ran)))  # the user layer's command is the one kept

    def test_different_checks_in_the_two_layers_both_run(self):
        engine, other = self.fake("devenv_engine.py"), self.fake("other_check.py")
        self.layers(f"{sys.executable} {engine} dispatch order", f"{sys.executable} {other}")
        self.assertIsNone(self.call(self.order()))
        self.assertEqual(1, len(self.runs("devenv_engine.py")))
        self.assertEqual(1, len(self.runs("other_check.py")))


class RunnerLogTests(unittest.TestCase):
    """Main decision 7 (judge L1, e9 E11): `--log` overwrites only a runner log and empties only its `.d` folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        (self.base / "root" / "tests").mkdir(parents=True)
        (self.base / "root" / "tests" / "test_a.py").write_text(
            "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n", encoding="utf-8")

    def run_runner(self, log):
        return subprocess.run([sys.executable, str(SCRIPTS / "test_runner.py"), "--root", str(self.base / "root"),
                               "--log", str(log)], capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_a_file_that_is_not_a_runner_log_is_kept(self):
        note = self.base / "notes.md"
        for text in ("my notes, not a runner log\n", "test_a.py rc=0 ran=1 ok secs=0.1\nmy line\n",
                     "test_a.py rc=0 ran=1 fine secs=0.1\n"):
            note.write_text(text, encoding="utf-8")
            (self.base / "notes.md.d").mkdir(exist_ok=True)
            (self.base / "notes.md.d" / "keep.txt").write_text("keep\n", encoding="utf-8")
            with self.subTest(text=text):
                proc = self.run_runner(note)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("not a runner log", proc.stderr)
                self.assertEqual(text, note.read_text(encoding="utf-8"))
                self.assertTrue((self.base / "notes.md.d" / "keep.txt").is_file())

    def test_a_folder_or_special_file_is_refused(self):
        folder = self.base / "logdir"
        folder.mkdir()
        self.assertEqual(2, self.run_runner(folder).returncode)
        fifo = self.base / "pipe.log"
        os.mkfifo(fifo)
        proc = self.run_runner(fifo)  # must not wait on the pipe
        self.assertEqual(2, proc.returncode)

    def test_a_runner_log_is_written_anew_and_its_folder_emptied(self):
        log = self.base / "run.log"
        log.write_text("test_old.py rc=-9 ran=0 timeout secs=600.0\ntest_a.py rc=0 ran=1 ok secs=0.4\n",
                       encoding="utf-8")
        (self.base / "run.log.d").mkdir()
        (self.base / "run.log.d" / "test_old.py.txt").write_text("old\n", encoding="utf-8")
        proc = self.run_runner(log)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, len(log.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(["test_a.py.txt"], sorted(p.name for p in (self.base / "run.log.d").glob("*.txt")))
        empty = self.base / "empty.log"
        empty.write_text("", encoding="utf-8")
        self.assertEqual(0, self.run_runner(empty).returncode)

    def test_a_new_log_beside_a_folder_of_other_files_keeps_them(self):
        log = self.base / "new.log"
        (self.base / "new.log.d").mkdir()
        (self.base / "new.log.d" / "keep.txt").write_text("keep\n", encoding="utf-8")
        proc = self.run_runner(log)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue((self.base / "new.log.d" / "keep.txt").is_file())


class OrderLineKeyTests(unittest.TestCase):
    """Main decision 5 (xhigh M and L): the order line key is read as a value, and the mechanical-edit tier asks for
    the line."""

    def test_the_key_is_a_read_key(self):
        ad = load("agent_def")
        self.assertIn("devenv-requires-order-line", ad.READ_KEYS)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.md"
            path.write_text("---\nname: x\ndescription: d\ndevenv-requires-order-line:\n  a: b\n---\n", encoding="utf-8")
            with self.assertRaises(ad.Broken):
                ad.frontmatter(path)

    def test_the_three_implementation_tiers_ask_for_the_order_line(self):
        ad = load("agent_def")
        for name in ("executor" + "-med", "executor" + "-high", "executor" + "-max"):
            fields = ad.frontmatter(ROOT / "baseline" / "files" / "agents" / f"{name}.md")
            self.assertEqual("Order file", fields.get("devenv-requires-order-line"), name)
        for name in ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max", "explorer" + "-low"):
            fields = ad.frontmatter(ROOT / "baseline" / "files" / "agents" / f"{name}.md")
            self.assertNotIn("devenv-requires-order-line", fields, name)


class RuleTextTests(unittest.TestCase):
    """Main decision 8 (xhigh L, TD-059): the routing rule says how the entry script runs and which orders run the
    whole suite."""

    def test_the_routing_rule_sentences(self):
        text = " ".join((ROOT / "baseline" / "files" / "rules" / "subagent-model-routing.md").read_text(
            encoding="utf-8").split())
        for needle in ("`<python> ~/.claude/scripts/devenv_engine.py …`",
                       "(`executor" + "-med`, `executor" + "-high`, `executor" + "-max`) carries one line "
                       "`Order file: <absolute path>`",
                       "`run: <python> scripts/test_runner.py --root <tree>` → exit 0",
                       "the hook refuses a `*-verdict*.md` file written by an implementation tier"):
            self.assertIn(needle, text)
        scope = " ".join((ROOT / "baseline" / "files" / "rules" / "main-session-scope.md").read_text(
            encoding="utf-8").split())
        for needle in ("is written to the verdict file by the main session itself",
                       "carries the `Order file:` line where a `## dispatch-check` command is set"):
            self.assertIn(needle, scope)


if __name__ == "__main__":
    unittest.main()
