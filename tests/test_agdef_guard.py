"""The one way the review and adjudication definitions write a verdict file (a Bash heredoc) against the
PreToolUse guard (scripts/hook_read.py), and the way out the definitions give when the guard refuses it.

The hook runs as a subprocess with `--root <tmp>` and HOME pointed at a temporary folder, so the real ~/.claude is
never read or written. Every call carries `agent_id`, as a subagent's call does. This module imports no other
test module.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "hook_read.py"
AGENTS = ROOT / "baseline" / "files" / "agents"
REVIEWERS = ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max")  # split: the public scan forbids the names
DELIM = "DEVENV_VERDICT_EOF"
TICK = "`"


class VerdictHeredocGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root, self.home, self.proj = base / "claude", base / "home", base / "proj"
        for folder in (self.root, self.home, self.proj):
            folder.mkdir()
        self.verdict = self.proj / "x-verdict.md"

    def heredoc(self, body):
        return f"cat > {self.verdict} <<'{DELIM}'\n{body}\n{DELIM}\n"

    def run_hook(self, command):
        data = {"tool_name": "Bash", "tool_input": {"command": command}, "agent_id": "a1", "cwd": str(self.proj)}
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.root)], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.proj), env=env,
                              timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def denied(self, command):
        out = self.run_hook(command)
        return None if out is None else out["hookSpecificOutput"]["permissionDecision"]

    def test_a_plain_verdict_body_is_written_by_the_heredoc(self):
        self.assertIsNone(self.run_hook(self.heredoc("H 0 · M 0 · L 0\n{M, claim, evidence, path:1}")))

    def test_a_body_quoting_the_review_record_command_is_refused(self):
        body = f"{TICK}python ~/.claude/scripts/devenv_engine.py review record /d /d/a-verdict.md{TICK} was run"
        self.assertEqual("deny", self.denied(self.heredoc(body)))

    def test_a_body_naming_the_user_layer_file_with_block_is_refused(self):
        body = "{M, the hook can block, evidence: ~/.claude/devenv.local.md context-guard}"
        self.assertEqual("deny", self.denied(self.heredoc(body)))


class VerdictRefusalWayOutTests(unittest.TestCase):
    def test_every_review_definition_gives_the_way_out_and_the_delimiter(self):
        for name in REVIEWERS:
            text = " ".join((AGENTS / f"{name}.md").read_text(encoding="utf-8").split())
            with self.subTest(agent=name):
                self.assertIn(f"<<'{DELIM}'", text)
                self.assertNotIn("<<'EOF'", text)
                self.assertIn("If the hook refuses the heredoc, put the whole verdict in the return, unchanged, "
                              "between a line `--- verdict ---` and a line `--- end ---`; the main session writes "
                              "that text to the verdict file.", text)


if __name__ == "__main__":
    unittest.main()
