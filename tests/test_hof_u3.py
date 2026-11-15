"""hof-u3: the SessionStart hook's latest-handoff line and the main-session rule sentence."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "hook_session_start.py"
RULE = ROOT / "baseline" / "files" / "rules" / "context-stop-handoff.md"
SID = "00000000-0000-4000-8000-0000000000bb"
LINE = ("[devenv] latest handoff of this project: ~/.claude/handoffs/2026-11-15-newer-session.tmp "
        "(not read in this session)")
RULE_SENTENCE = ("- When the work continues earlier work, first run /devenv:resume-handoff: pick the handoff, read it, "
                 "and check the state of the work it lists as running, before anything else.")
STOP_LINE = "- That block is the main session's stopping point:"


class HandoffLineTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.root = self.tmp / "state"
        self.log = self.tmp / "logs" / "budget.log"

    def env(self, home=None):
        env = {k: v for k, v in os.environ.items() if k not in ("HANDOFF_LOG",)}
        home = home or self.home
        env.update(HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8")
        return env

    @staticmethod
    def body(top):
        return f"**Toplevel:** {top}\n\n## Exact Next Step\n\n1. Run the tests.\n"

    def put(self, name, top, mtime=None, home=None):
        folder = (home or self.home) / ".claude" / "handoffs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(self.body(top), encoding="utf-8")
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def common(self, top=None):
        top = top or self.proj
        self.put("2026-11-14-older-session.tmp", top, mtime=1_700_000_000)
        self.put("2026-11-15-newer-session.tmp", top, mtime=1_700_100_000)

    def run_hook(self, *args, source="startup", hook=HOOK, home_arg=True, root_arg=True, drop_source=False,
                 cwd=None):
        payload = {"session_id": SID, "cwd": str(cwd or self.proj), "hook_event_name": "SessionStart"}
        if not drop_source:
            payload["source"] = source
        argv = [sys.executable, str(hook), "--log", str(self.log)]
        if root_arg:
            argv += ["--root", str(self.root)]
        if home_arg:
            argv += ["--home", str(self.home)]
        argv += list(args)
        return subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=self.env(), cwd=str(self.tmp), timeout=60)

    def out(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        if not proc.stdout.strip():
            return "", ""
        data = json.loads(proc.stdout)
        context = data.get("hookSpecificOutput", {}).get("additionalContext", "")
        return context, data.get("systemMessage", "")

    def assert_no_line(self, proc):
        context, message = self.out(proc)
        self.assertNotIn("latest handoff", context)
        self.assertNotIn("latest handoff", message)
        self.assertEqual(proc.stderr, "")
        return context, message

    def test_a_startup_names_the_newest_handoff_once(self):
        self.common()
        proc = self.run_hook()
        context, message = self.out(proc)
        self.assertEqual(context.count(LINE), 1, context)
        self.assertNotIn("2026-11-14-older-session.tmp", context)
        self.assertTrue(message, "the baseline step prints a systemMessage with --home, so the check below is real")
        self.assertNotIn("latest handoff", message)
        self.assertEqual(proc.stderr, "")

    def test_a2_missing_source_counts_as_startup(self):
        self.common()
        context, _ = self.out(self.run_hook(drop_source=True))
        self.assertEqual(context.count(LINE), 1, context)

    def test_b_no_handoff_file_no_line(self):
        proc = self.run_hook()
        self.assert_no_line(proc)
        self.assertEqual(proc.stderr, "")

    def test_b2_handoff_folder_is_a_file_no_line(self):
        (self.home / ".claude" / "handoffs").write_text("not a folder", encoding="utf-8")
        proc = self.run_hook()
        self.assert_no_line(proc)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(proc.returncode, 0)

    def test_c_other_project_only_no_line(self):
        other = self.tmp / "other"
        other.mkdir()
        self.common(top=other)
        self.assert_no_line(self.run_hook())

    def test_d_compact_no_line(self):
        self.common()
        self.assert_no_line(self.run_hook(source="compact"))

    def test_e_resume_no_line(self):
        self.common()
        self.assert_no_line(self.run_hook(source="resume"))

    def test_f_clear_names_the_newest_handoff_once(self):
        self.common()
        context, _ = self.out(self.run_hook(source="clear"))
        self.assertEqual(context.count(LINE), 1, context)

    def test_g_root_without_home_is_replay_no_line(self):
        self.common()
        self.assert_no_line(self.run_hook(home_arg=False))

    def test_h_broken_module_is_one_stderr_line(self):
        self.common()
        scripts = self.tmp / "scripts-copy"
        shutil.copytree(ROOT / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
        (scripts / "handoff_state.py").write_text('raise RuntimeError("broken for test")\n', encoding="utf-8")
        proc = self.run_hook(hook=scripts / "hook_session_start.py")
        context, message = self.out(proc)
        self.assertEqual(proc.stderr.strip().splitlines(),
                         ["hook_session_start: latest handoff not read (RuntimeError: broken for test)"])
        self.assertEqual(proc.stderr.count("\n"), 1)
        self.assertNotIn("latest handoff", context)

    def test_k_git_subfolder_cwd_names_the_handoff(self):
        repo = self.tmp / "repo"
        sub = repo / "pkg" / "src"
        sub.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True, env=self.env())
        self.put("2026-11-14-older-session.tmp", repo.resolve(), mtime=1_700_000_000)
        self.put("2026-11-15-newer-session.tmp", repo.resolve(), mtime=1_700_100_000)
        proc = self.run_hook(cwd=sub)
        context, _ = self.out(proc)
        self.assertEqual(context.count(LINE), 1, context)
        self.assertEqual(proc.stderr, "")

    def test_l_check_handoff_load_failure_keeps_stdout_json(self):
        self.common()
        scripts = self.tmp / "scripts-copy"
        shutil.copytree(ROOT / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
        (scripts / "check_handoff.py").write_text('raise RuntimeError("broken for test")\n', encoding="utf-8")
        proc = self.run_hook(hook=scripts / "hook_session_start.py")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)  # one JSON value: a load WARNING must not reach stdout
        context = data["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context.count(LINE), 1, context)
        self.assertEqual(proc.stderr, "")

    def test_m_systemexit_on_load_is_one_stderr_line(self):
        self.common()
        scripts = self.tmp / "scripts-copy"
        shutil.copytree(ROOT / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
        (scripts / "handoff_state.py").write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        proc = self.run_hook(hook=scripts / "hook_session_start.py")
        context, _ = self.out(proc)
        self.assertEqual(proc.stderr.strip().splitlines(),
                         ["hook_session_start: latest handoff not read (SystemExit: 3)"])
        self.assertNotIn("latest handoff", context)

    def test_i_rule_sentence_once_between_stop_line_and_blank(self):
        lines = RULE.read_text(encoding="utf-8").split("\n")
        hits = [i for i, ln in enumerate(lines) if ln == RULE_SENTENCE]
        self.assertEqual(len(hits), 1, hits)
        i = hits[0]
        self.assertTrue(lines[i - 1].startswith(STOP_LINE), lines[i - 1])
        self.assertEqual(lines[i + 1], "")

    def test_j_handoff_folder_follows_home_not_the_home_flag(self):
        self.common()
        other = self.tmp / "otherhome"
        (other / ".claude").mkdir(parents=True)
        self.put("2026-11-16-homeflag-session.tmp", self.proj, mtime=1_700_200_000, home=other)
        proc = subprocess.run([sys.executable, str(HOOK), "--log", str(self.log), "--root", str(self.root),
                               "--home", str(other)],
                              input=json.dumps({"session_id": SID, "cwd": str(self.proj), "source": "startup",
                                                "hook_event_name": "SessionStart"}),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=self.env(),
                              cwd=str(self.tmp), timeout=60)
        context, _ = self.out(proc)
        self.assertEqual(context.count(LINE), 1, context)
        self.assertNotIn("homeflag", context)


if __name__ == "__main__":
    unittest.main()
