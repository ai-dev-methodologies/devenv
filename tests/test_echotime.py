"""Tests for memo echotime D1 and D3 of scripts/hook_read.py: in a project with a seal folder the subagent closed allow
list (guard 14) takes a bare `echo` segment whose words hold only allow-listed ASCII characters and `$?`, and refuses
every near form as before; the refusal text names the form. The `timeout` prefix (memo D2) is not built in this unit
(the order's change after dispatch); memo optable D2 built it later.

Most tests run the hook as a subprocess with `--root <tmp>` standing in for ~/.claude and HOME pointed at a temporary
folder, the call's folder a temporary git repository with `.improve/state/dispatch-seal`; a subagent call carries
`agent_id`. The table test calls the judgement functions in this process. Only made-up paths are used. This module
imports no other test module.
"""
import importlib.util
import json
import os
import re
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_echotime", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
R = "uv run --no-project python scripts/test_runner.py --root . --only test_docs.py"
SENTENCE = ("An `echo` segment (words of ASCII letters, digits, quotes, `_-.,:/=+%@` and `$?` only, none starting "
            "with `=`) is allowed too; read a test run's end state from the runner's summary line (with `; echo $?` "
            "added, the shell's end state is echo's).")
NO_DOLLAR = "with no `$` (outside `$?` in an echo segment), backtick,"
# The fixed refusal text of the closed allow list, written out here (refusewhy fix pass 1, cross review M1)
FIXED = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. A subagent command that names "
         "an engine script, the order seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file "
         "(-verdict) runs only as a read (cat, head, tail, grep, rg, sed -n, wc, ls, jq, find, git "
         "diff/log/show/status), a test run (python -m unittest; before the script, python takes only -I, -B, -u and "
         "`uv run` only --no-project, --frozen, --directory, --python or -p with a version; a `nice` or `timeout "
         "<number>` prefix is allowed), an engine read "
         "(dispatch order --dry-run, dispatch "
         "audit, review status, lanes table/check) or a review lane's verdict heredoc, with no `$` (outside `$?` in an "
         "echo segment), backtick, other heredoc or write into those places. An `echo` segment (words of ASCII "
         "letters, digits, quotes, `_-.,:/=+%@` and `$?` only, none starting with `=`) is allowed too; read a test "
         "run's end state from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). "
         "Say in your return what should be run.")
# The kinds a closed allow list refusal names after its fixed text (memo refusewhy D1), written out here
KINDS = ("variable assignment", "\\$ character", "backtick", "heredoc or here-string", "group or brace",
         "background or case separator", "unreadable command", "verdict file written by an implementation tier",
         "write into a guarded place",
         "echo outside the accepted form(?: after a folder change the guard cannot follow)?",
         r"known program in a form not on the list(?: \(W(?:, W){0,2}\))?",
         r"segment not on the list(?: \(W(?:, W){0,2}\))?", "not explained: time limit")
KIND = "|".join(k.replace("W", "[A-Za-z0-9_][A-Za-z0-9_-]{0,31}") for k in KINDS)
REFUSED_HERE = re.compile(rf" Refused here: (?:{KIND})(?:; (?:{KIND}))*\.")


def make_project(top):
    """A git repository under `top` with a seal folder, `.improve/engine` and `notes`; returns (root, home, proj)."""
    root, home, proj = top / "root", top / "home", top / "proj"
    for d in (root, home, proj):
        d.mkdir()
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    for d in (proj / ".improve" / "state" / "dispatch-seal", proj / ".improve" / "engine", proj / "notes"):
        d.mkdir(parents=True)
    return root, home, proj


class EchoTimeCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.proj = make_project(self.tmp)

    def sub(self, command, cwd=None):
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(cwd or self.proj),
                "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "tool_use_id": "toolu_1", "agent_id": "a0123456789abcdef", "agent_type": "general-purpose"}
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              cwd=cwd or self.proj, env=env, timeout=20)
        self.assertEqual(0, proc.returncode, proc.stderr)
        if not proc.stdout.strip():
            return "allow", ""
        spec = json.loads(proc.stdout).get("hookSpecificOutput") or {}
        return spec.get("permissionDecision") or "allow", spec.get("permissionDecisionReason") or ""

    def allow_sub(self, commands):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertEqual("allow", self.sub(cmd)[0])

    def deny_sub(self, commands):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertEqual("deny", self.sub(cmd)[0])

    def deny_closed(self, commands, cwd=None):
        """Each command is refused by the closed allow list (guard 14), not by an earlier guard: the fixed text, then
        ` Refused here: ` and kinds of the closed list (memo refusewhy D2)."""
        for cmd in commands:
            with self.subTest(cmd=cmd):
                decision, reason = self.sub(cmd, cwd=cwd)
                self.assertEqual("deny", decision)
                self.assertTrue(reason.startswith(FIXED), reason)
                self.assertIsNotNone(REFUSED_HERE.fullmatch(reason[len(FIXED):]), reason)


class TestEchoSegment(EchoTimeCase):
    """D1: a bare `echo` segment of allow-listed words and `$?` passes; every near form is refused as before."""

    def test_an_echo_segment_after_a_test_run_passes(self):
        self.allow_sub((f"{R}; echo done", f"{R}; echo $?", f'{R}; echo "exit $?"', f"{R}; echo exit=$?",
                        f"{R} && echo ok || echo no",
                        f'{R} > /tmp/x.log 2>&1; echo "exit $?"; tail -5 /tmp/x.log', f"{R}; echo ok",
                        f"{R}; echo no", f"{R}; echo EXIT0"))

    def test_a_character_outside_the_echo_allow_list_is_refused(self):
        # fix pass 1 (review H, cross review H1, H4, M3): zsh subscripts and modifiers after `$?`, `~`, `=`, globs,
        # braces, and a no-break space that makes `echo` part of another program name; fix pass 2: a blank other
        # than a space or a tab before `echo` (review r2 H)
        self.deny_closed((f"{R}; echo $?[a=3]", 'echo "$?[PATH=0]"; cat scripts/records.py', f"{R}; echo $?[HOME]",
                          f"{R}; echo $?:h", f"{R}; echo $?x", f"{R}; echo ~root", f"{R}; echo =cat",
                          f"{R}; echo '=cat'", f"{R}; echo [a-z]", "cat scripts/records.py; echo '}'",
                          "cat scripts/records.py; echo ~", f"{R}; echo\u00a0x ok", f"{R}; echo a*", f"{R}; echo a[1",
                          f"{R}; \u00a0echo ok", f"{R}; \x0becho ok"))

    def test_a_word_that_starts_with_equals_after_quotes_or_a_tab_is_refused(self):
        # fix pass 2 (structure review m4, m5): the quotes are dropped and a tab splits words before the `=` check
        self.deny_closed((f'{R}; echo "=cat"', f"{R}; echo\t=cat", f"{R}; echo ok\t=cat"))

    def test_a_dollar_in_a_comment_after_echo_is_refused(self):
        # fix pass 2 (structure review m9): a comment is no echo word, so its `$` stays in the rest of the command
        self.deny_closed((f"{R}; echo ok #$HOME", f"{R}; echo ok # $x"))

    def test_the_echo_closed_name_check_follows_a_folder_change(self):
        # fix pass 1 (cross review H3): the folders the whole command reaches count for the echo segment too;
        # fix pass 2 (structure review m7): after a folder change this reader cannot follow, no echo is taken
        self.deny_closed(("cd .improve/engine && echo x-verdict.md", "cd - && echo x-verdict.md"))

    def test_after_a_cd_with_two_operands_no_echo_is_taken(self):
        # fix pass 3 (cross review H2): zsh's `cd <old> <new>` puts <new> in place of <old> in the folder's path,
        # which this reader does not follow (`notes/notes` exists, so the folders this reader does follow are real)
        (self.proj / "notes" / "notes").mkdir()
        self.deny_closed(("cat ../scripts/records.py; cd notes .improve/engine && echo x-verdict.md",),
                         cwd=self.proj / "notes")
        self.deny_closed(("cat scripts/records.py; cd a b && echo ok",))
        # fix pass 5 (second judgment M): `pushd` too, and each spelling the shell reads as `cd`
        self.deny_closed(("cat ../scripts/records.py; pushd notes .improve/engine && echo x-verdict.md",
                          "cat ../scripts/records.py; 'cd' notes .improve/engine && echo x-verdict.md",
                          'cat ../scripts/records.py; "cd" notes .improve/engine && echo x-verdict.md',
                          "cat ../scripts/records.py; \\cd notes .improve/engine && echo x-verdict.md"),
                         cwd=self.proj / "notes")

    def test_a_dollar_other_than_dollar_question_mark_in_echo_is_refused(self):
        self.deny_closed((f"{R}; echo $HOME", f"{R}; echo $?$HOME", f"{R}; echo $(cat f)",
                          f"{R}; echo ${{PIPESTATUS[0]}}", f'{R}; echo "$HOME"'))

    def test_a_backtick_or_a_redirection_in_echo_is_refused(self):
        self.deny_closed((f"{R}; echo `date`", f"{R}; echo x > f", f"{R}; echo x 2>&1", f"{R}; echo x < f",
                          f"{R}; echo x >> notes/a"))

    def test_echo_by_a_path_is_refused(self):
        self.deny_closed((f"{R}; /tmp/x/echo ok", f"{R}; ./echo ok"))

    def test_echo_on_a_side_of_a_pipe_is_refused(self):
        # the left side (memo D1) and, the narrower choice, the right side too; fix pass 3 (cross review H4): `|&`
        # with echo on its left
        self.deny_closed(("echo ok | cat scripts/records.py", f"{R}; echo ok | tail -1", f"{R} | echo ok",
                          f"{R} |& echo ok", "echo ok |& cat scripts/records.py"))

    def test_echo_that_names_a_closed_name_itself_is_refused(self):
        self.deny_sub((f"{R}; echo scripts/records.py add x", f'{R}; echo "a; python3 scripts/records.py add x"'))
        self.deny_closed(("cat notes/a; echo scripts/test_runner.py", "cat notes/a; echo scripts/records.py"))

    def test_the_dollar_check_still_holds_outside_the_echo_segment(self):
        self.deny_closed((f"W=x; {R} $W", f"{R} --only $?", 'cat notes/zz; sed -n "$?w scripts/records.py" notes/a',
                          f"{R}; echo $?; cat $HOME/x",
                          'cat scripts/records.py "$HOME"; echo ok'))  # fix pass 4: the `$` before the echo

    def test_a_group_is_refused(self):
        self.deny_closed((f"( {R} ; echo x )", f"{{ {R} ; echo x ; }}"))


# The table of fix pass 2: every character at every place of an echo segment inside a command that names an engine
# script, judged in this process. The accepted characters of each place are written out here, not taken from the
# implementation, so a change of its rule shows as a cell that differs.
# fix pass 4: KELVIN SIGN and LONG S, which a case-blind match folds into `k` and `s`
CHARS = [chr(i) for i in range(0x20, 0x7f)] + ["\t", "\u00a0", "\u2003", "\u3000", "\uff15", "\uff04", "\u212a",
                                               "\u017f"]
# fix pass 3 (cross review H3): control characters other than the tab, tried in quotes, where the shell keeps them
CONTROLS = ["\x00", "\x01", "\n", "\x0b", "\x0c", "\r", "\x1b", "\x1f"]
QUOTED = ("in single quotes", "in double quotes")
WORD = string.ascii_letters + string.digits + "_-.,:/+%@"
LEAD = "cat scripts/records.py; "
PLACES = {  # place: (segment with X for the character, the characters with which the command passes)
    # `;` leaves an empty segment and `#` makes the rest a comment: the command is then the read alone
    "before echo": ("Xecho ok", " \t;#"),
    "right after echo": ("echoXok", " \t"),
    # `#` after a blank starts a comment: `echo ` is left
    "first character of a word": ("echo Xok", WORD + " \t#"),
    "inside a word": ("echo oXk", WORD + "= \t"),
    # `;` at the end leaves an empty segment
    "end of a word": ("echo okX", WORD + "= \t;"),
    "in single quotes": ("echo 'oXk'", WORD + "= \t\""),
    "in double quotes": ('echo "oXk"', WORD + "= \t'"),
    "right after $?": ("echo $?X ok", " \t"),
}


class TestEchoTable(unittest.TestCase):
    """Fix pass 2 (structure choice 3): places x characters of the echo segment, with closed_out and echo_segment
    called in this process."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root, _, cls.proj = make_project(Path(tmp.name).resolve())

    def test_every_place_and_character_is_judged_as_written_here(self):
        wrong, cells = [], 0
        for place, (segment, accepted) in PLACES.items():
            for c in CHARS + (CONTROLS if place in QUOTED else []):
                cells += 1
                command = LEAD + segment.replace("X", c)
                passes = not hook_read.closed_out(command, {"cwd": str(self.proj)}, str(self.root))
                if passes != (c in accepted):
                    wrong.append(f"{place} {c!r}: {'passes' if passes else 'refused'}")
        self.assertEqual(len(PLACES) * 103 + len(QUOTED) * len(CONTROLS), cells)
        self.assertEqual([], wrong)

    def test_the_echo_function_takes_only_a_space_or_a_tab_before_echo(self):
        folders = {str(self.proj)}
        for c in CHARS + ["\x0b", "\x0c", "\r", "\x1c", "\x85", "\u2028"]:
            with self.subTest(c=c):
                taken = hook_read.echo_segment(c + "echo ok", lambda: folders, str(self.root))
                self.assertEqual(c in " \t", taken)


class TestTimeoutPrefix(EchoTimeCase):
    """The order's change after dispatch (structure choice 3): the `timeout` prefix (memo D2) was not built here; memo
    optable D2 built it later, so a command with it is judged as without it."""

    def test_a_timeout_prefix_is_judged_as_without_it(self):
        self.allow_sub((f"timeout 500 {R}", f"nice -n 10 timeout 500 {R}",
                        "timeout 5 /tmp/x/cat scripts/records.py"))


class TestStillPasses(EchoTimeCase):
    """Calls that pass now keep passing (memo fact 2 and the order's run line)."""

    def test_the_passing_elements_and_the_order_line(self):
        self.allow_sub((f"cd notes; {R}", f"cd notes && {R}", f"nice -n 10 {R}", f"{R} | tail -5",
                        f"{R} 2>&1 | tail -5", f"{R} > /tmp/x.log 2>&1", f"{R} > /tmp/x.log 2>&1; tail /tmp/x.log",
                        "uv run --no-project --directory ../tree python scripts/test_runner.py --root ../tree "
                        "--only test_docs.py"))


class TestRefusalText(unittest.TestCase):
    """D3: the fixed refusal text names the echo form and the end-state hint; it carries no command text."""

    def test_the_closed_reason_holds_the_sentence(self):
        self.assertIn(SENTENCE, hook_read.CLOSED_REASON)
        self.assertIn(NO_DOLLAR, hook_read.CLOSED_REASON)
        self.assertIn("a `nice` or `timeout <number>` prefix is allowed", hook_read.CLOSED_REASON)  # memo optable D3
        self.assertTrue(hook_read.CLOSED_REASON.endswith(SENTENCE + " Say in your return what should be run."))


if __name__ == "__main__":
    unittest.main()
