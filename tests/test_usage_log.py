"""Tests for scripts/usage_log.py: one line per run of an engine script, and no change in what the script does.

Every run uses a temporary HOME and starts without the variables that steer the record, so the real record is never
written. The small scripts of `Case.fake` end with the `__main__` block of a real engine script (records.py), so the
block itself is what is tested. No script is named by hand in the two tests that guard against a missing record
(PopulationTests): the population is read from `scripts/` and `hooks/hooks.json`.
"""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(ROOT / "tests"))

import test_dispatch_check as orders  # noqa: E402  the sandbox helpers; its test classes are not imported
import test_hook_agent as gate  # noqa: E402  likewise

FIELDS = ["ts", "version", "kind", "name", "mode", "exit", "elapsed_ms", "session_id", "cwd", "caller", "reasons"]
SWITCH, CALLER = "DEVENV_USAGE_LOG", "DEVENV_USAGE_CALLER"
CLEARED = (SWITCH, CALLER, "HANDOFF_LOG", "HANDOFF_CALLER", "HANDOFF_CHECKER", "CLAUDE_CODE_SESSION_ID",
           "CLAUDE_CONFIG_DIR")
SESSION = "0e0e0e0e-1111-4222-8333-555555555555"
GUARD = 'if __name__ == "__main__":\n'
PLAIN = GUARD + "    sys.exit(main())\n"
TIMEOUT = 120


def load(name, folder=SCRIPTS):
    spec = importlib.util.spec_from_file_location(f"{name}_for_usage_log", folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def clean_env(home, **extra):
    env = {k: v for k, v in os.environ.items() if k not in CLEARED}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8", **extra)
    return env


def dev_mode(home, text='{"on": true, "since": "2026-11-10T01:02:03Z"}'):
    state = Path(home) / ".claude" / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "devenv-dev.json").write_text(text + "\n", encoding="utf-8")


def month():
    return f"{datetime.now(timezone.utc):%Y-%m}.jsonl"


def usage_lines(folder):
    """Every record in `folder`: the empty lines are skipped, and a broken line fails the test."""
    folder = Path(folder)
    return [json.loads(line) for path in sorted(folder.glob("*.jsonl")) if folder.is_dir()
            for line in path.read_text(encoding="utf-8").splitlines() if line]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.usage = self.home / ".claude" / "state" / "usage"
        self.work = self.tmp / "work"
        self.work.mkdir()
        dev_mode(self.home)

    def fake(self, body, name="fake.py", wrapped=True):
        """A script whose main() is `body`: with the record module beside it and the `__main__` block of records.py,
        or as the same script was before (`wrapped=False`)."""
        folder = self.tmp / ("wrapped" if wrapped else "plain")
        folder.mkdir(exist_ok=True)
        end = PLAIN
        if wrapped:
            for part in ("usage_log.py", "devenv_state.py", "run_log.py"):
                if (SCRIPTS / part).is_file():
                    (folder / part).write_bytes((SCRIPTS / part).read_bytes())
            block = (SCRIPTS / "records.py").read_text(encoding="utf-8").split(GUARD, 1)[1]
            end = GUARD + block.replace('"records.py"', f'"{name}"')
        head = "import atexit, importlib.util, os, signal, sys\nfrom pathlib import Path\n\n\n"
        lines = "".join(f"    {line}\n" for line in body.splitlines())
        path = folder / name
        path.write_text(f"{head}def main():\n{lines}\n\n{end}", encoding="utf-8")
        return path

    def start(self, script, *args, flags=(), env=None, cwd=None):
        return subprocess.run([sys.executable, *flags, str(script), *map(str, args)], stdin=subprocess.DEVNULL,
                              capture_output=True, cwd=str(cwd or self.work), env=env or clean_env(self.home),
                              timeout=TIMEOUT)

    def lines(self):
        return usage_lines(self.usage)

    def one(self):
        found = self.lines()
        self.assertEqual(1, len(found), found)
        return found[0]


class SameResultTests(Case):
    """(a) The wrapped run and the plain run have the same output, errors and exit code."""
    TALK = "print('out'); print('err', file=sys.stderr)\n"

    def both(self, body, *args, **kw):
        plain = self.start(self.fake(body, wrapped=False), *args, **kw)
        wrapped = self.start(self.fake(body), *args, **kw)
        return plain, wrapped

    def test_a_same_output_and_exit_code(self):
        for end, code in (("return 0", 0), ("return 1", 1), ("return 2", 2), ("return 6", 6), ("return None", 0),
                          ("return True", 1), ("return -1", 255), ("return 2 ** 80", 255), ("return 'a text'", 1),
                          ("sys.exit(3)", 3), ("sys.exit('a text')", 1), ("sys.exit(None)", 0),
                          ("raise SystemExit", 0)):
            with self.subTest(end=end):
                before = len(self.lines())
                plain, wrapped = self.both(self.TALK + end)
                self.assertEqual(code, plain.returncode)
                self.assertEqual((plain.returncode, plain.stdout, plain.stderr),
                                 (wrapped.returncode, wrapped.stdout, wrapped.stderr))
                found = self.lines()
                self.assertEqual(before + 1, len(found))
                self.assertEqual(None if "80" in end else code, found[-1]["exit"])  # out of a C int: not known

    def test_a_unhandled_exception_keeps_type_last_line_code_and_frames_from_main(self):
        plain, wrapped = self.both(self.TALK + "def inner():\n    raise ValueError('a reason')\ninner()")
        self.assertEqual((1, plain.stdout), (wrapped.returncode, wrapped.stdout))

        def tail(proc, folder):
            text = proc.stderr.decode("utf-8").replace(str(self.tmp / folder), "X")
            self.assertIn("Traceback (most recent call last):", text)
            return text[text.index(", in main\n"):]
        self.assertEqual(tail(plain, "plain"), tail(wrapped, "wrapped"))
        self.assertTrue(wrapped.stderr.decode("utf-8").endswith("ValueError: a reason\n"), wrapped.stderr)
        self.assertEqual(1, self.one()["exit"])

    def test_a_signals_end_the_run_as_before(self):
        plain, wrapped = self.both(self.TALK + "sys.stdout.flush(); os.kill(os.getpid(), signal.SIGTERM); return 0")
        self.assertEqual((-15, plain.stdout, plain.stderr), (wrapped.returncode, wrapped.stdout, wrapped.stderr))
        self.assertEqual([], self.lines())  # a run killed by a signal cannot leave a line
        plain, wrapped = self.both(self.TALK + "raise KeyboardInterrupt")
        self.assertEqual((plain.returncode, plain.stdout), (wrapped.returncode, wrapped.stdout))
        self.assertEqual(-2, wrapped.returncode)
        self.assertIsNone(self.one()["exit"])  # the process ends by the signal, not with an exit code

    def test_a_folder_arguments_and_main_module_are_untouched(self):
        body = ("os.chdir('/')\n"
                "atexit.register(lambda: print(sys.argv[1:], os.getcwd(), sorted(os.environ), sys.excepthook))\n"
                "return 0")
        plain, wrapped = self.both(body, "one", "--two")
        self.assertEqual((0, plain.stdout, plain.stderr), (wrapped.returncode, wrapped.stdout, wrapped.stderr))
        self.assertIn(b"['one', '--two'] /", wrapped.stdout)
        self.assertEqual(str(self.work), self.one()["cwd"])  # where the run started

    def test_a_isolated_run_leaves_a_line(self):
        plain, wrapped = self.both(self.TALK + "return 0", flags=("-I",))
        self.assertEqual((0, plain.stdout, plain.stderr), (wrapped.returncode, wrapped.stdout, wrapped.stderr))
        self.assertEqual("fake.py", self.one()["name"])


class LineTests(Case):
    """(b) The keys of a line, and nothing else of the run in it."""

    def test_b_the_line_has_exactly_the_fields(self):
        proc = self.start(self.fake("import time; time.sleep(0.05); return 6"),
                          env=clean_env(self.home, CLAUDE_CODE_SESSION_ID=SESSION))
        self.assertEqual(6, proc.returncode, proc.stderr)
        self.assertEqual([month()], [p.name for p in self.usage.iterdir()])
        rec = self.one()
        self.assertEqual(FIELDS, list(rec))
        self.assertRegex(rec["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertIs(int, type(rec["elapsed_ms"]))
        self.assertGreaterEqual(rec["elapsed_ms"], 50)
        self.assertEqual({"version": load("run_log").VERSION, "kind": "command", "name": "fake.py", "mode": None,
                          "exit": 6, "session_id": SESSION, "cwd": str(self.work), "caller": None, "reasons": None},
                         {k: v for k, v in rec.items() if k not in ("ts", "elapsed_ms")})

    def test_b_arguments_output_errors_and_environment_do_not_reach_the_line(self):
        private = ("/elsewhere/a-private-folder", "sk-live-0123456789abcdef", "PASSWORD=hunter2", "words of a user")
        env = clean_env(self.home, CLAUDE_CODE_SESSION_ID=private[1], DEVENV_USAGE_CALLER=private[0],
                        SOME_TOKEN=private[2])
        # a real name, so the run has a table of modes and still no word of the arguments is taken from outside it
        body = "print(sys.argv); print(sys.argv, file=sys.stderr); raise ValueError(sys.argv)"
        self.start(self.fake(body, name="records.py"), *private, env=env)
        rec = self.one()
        self.assertEqual((None, None, None, 1), (rec["mode"], rec["session_id"], rec["caller"], rec["exit"]))
        for path in self.usage.iterdir():
            text = path.read_text(encoding="utf-8")
            for word in private:
                self.assertNotIn(word, text)

    def test_b_a_folder_that_is_gone_leaves_only_cwd_empty(self):
        script = self.fake("return 0")
        gone = self.tmp / "gone"
        gone.mkdir()
        code = ("import os, subprocess, sys; os.chdir(sys.argv[1]); os.rmdir(sys.argv[1]); "
                "sys.exit(subprocess.run([sys.executable, sys.argv[2]]).returncode)")
        proc = subprocess.run([sys.executable, "-c", code, str(gone), str(script)], capture_output=True,
                              env=clean_env(self.home), timeout=TIMEOUT)
        self.assertEqual(0, proc.returncode, proc.stderr)
        rec = self.one()
        self.assertEqual(FIELDS, list(rec))
        self.assertEqual((None, 0, "fake.py"), (rec["cwd"], rec["exit"], rec["name"]))


class SwitchTests(Case):
    """(c) When nothing is written, nothing is printed and the result is the same."""

    def silent(self, **extra):
        proc = self.start(self.fake("print('out'); return 6"), env=clean_env(self.home, **extra))
        self.assertEqual((6, b"out\n", b""), (proc.returncode, proc.stdout, proc.stderr))

    def test_c_developer_mode_off_missing_or_unreadable(self):
        for text in ('{"on": false, "since": null}', "not json", "null", None):
            with self.subTest(text=text):
                if text is None:
                    (self.home / ".claude" / "state" / "devenv-dev.json").unlink()
                else:
                    dev_mode(self.home, text)
                self.silent()
                self.silent(**{SWITCH: str(self.tmp / "elsewhere")})
                self.assertFalse(self.usage.exists())
                self.assertFalse((self.tmp / "elsewhere").exists())

    def test_c_the_switch(self):
        for value in ("off", "", "on", "relative/folder", "~/folder"):
            with self.subTest(value=value):
                self.silent(**{SWITCH: value})
                self.assertFalse(self.usage.exists())
                self.assertEqual([], list(self.work.iterdir()))
        self.silent(**{SWITCH: str(self.tmp / "else" / "where")})
        self.assertFalse(self.usage.exists())
        self.assertEqual(["fake.py"], [r["name"] for r in usage_lines(self.tmp / "else" / "where")])

    def test_c_a_folder_that_cannot_be_made_or_written(self):
        self.usage.write_text("a file\n", encoding="utf-8")
        self.silent()
        self.assertEqual("a file\n", self.usage.read_text(encoding="utf-8"))
        self.usage.unlink()
        (self.usage / month()).mkdir(parents=True)  # a folder where the month's file belongs
        self.silent()
        self.assertEqual([], list((self.usage / month()).iterdir()))

    def test_i_a_link_is_not_written_through(self):
        target = self.tmp / "target"
        target.mkdir()
        self.usage.symlink_to(target, target_is_directory=True)
        self.silent()
        self.assertEqual([], list(target.iterdir()))
        self.usage.unlink()
        self.usage.mkdir()
        for exists in (True, False):  # a link to a file, and one that leads nowhere
            with self.subTest(exists=exists):
                other = self.tmp / f"other-{exists}"
                if exists:
                    other.write_text("", encoding="utf-8")
                link = self.usage / month()
                link.symlink_to(other)
                self.silent()
                self.assertEqual((exists, 0), (other.exists(), other.stat().st_size if exists else 0))
                link.unlink()

    def test_i_a_link_above_the_folder_is_not_looked_at(self):
        real = self.tmp / "real-home"
        self.home.rename(real)
        self.home.symlink_to(real, target_is_directory=True)
        self.silent()
        self.assertEqual("fake.py", self.one()["name"])


class FileTests(Case):
    def test_a_record_starts_with_its_line_break_and_has_none_at_its_end(self):  # G1
        for code in (6, 2):
            self.start(self.fake(f"return {code}"))
        text = (self.usage / month()).read_bytes()
        self.assertEqual([b"", 6, 2], [json.loads(line)["exit"] if line else line for line in text.split(b"\n")])

    def test_a_record_cut_at_any_byte_leaves_the_ones_around_it_whole(self):  # G1
        module, path = load("usage_log"), self.usage / month()

        def write(code):
            module.record("command", "fake.py", exit_code=code)
            return path.read_bytes()

        def whole(text):
            """The records a reader finds that skips empty and broken lines."""
            found = []
            for line in text.split(b"\n"):
                try:
                    found.append(json.loads(line)["exit"])
                except ValueError:
                    pass
            return found
        with mock.patch.dict(os.environ, clean_env(self.home), clear=True):
            first = write(1)
            second = write(2)[len(first):]
            for cut in range(len(second) + 1):
                path.write_bytes(first + second[:cut])
                self.assertEqual([1, 2, 3] if cut == len(second) else [1, 3], whole(write(3)), second[:cut])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads every file")
    def test_a_file_that_cannot_be_read_is_still_written(self):  # G1
        self.usage.mkdir()
        path = self.usage / month()
        path.write_bytes(b"")
        path.chmod(0o200)
        self.start(self.fake("return 6"))
        path.chmod(0o600)
        self.assertEqual(6, self.one()["exit"])

    def test_only_the_owner_reads_what_is_made_and_what_exists_keeps_its_mode(self):  # F7
        for mask in ("0", "0o022", "0o077"):
            with self.subTest(mask=mask):
                place = self.tmp / f"place-{mask}"
                script = self.fake(f"os.umask({mask}); return 0")
                self.start(script, env=clean_env(self.home, **{SWITCH: str(place)}))
                self.assertEqual((0o700, 0o600), (place.stat().st_mode & 0o777,
                                                  (place / month()).stat().st_mode & 0o777))
        place.chmod(0o755)
        (place / month()).chmod(0o644)
        self.start(script, env=clean_env(self.home, **{SWITCH: str(place)}))
        self.assertEqual(2, len(usage_lines(place)))
        self.assertEqual((0o755, 0o644), (place.stat().st_mode & 0o777, (place / month()).stat().st_mode & 0o777))


class ParallelTests(Case):
    def test_d_twenty_processes_leave_twenty_whole_lines(self):
        script = self.fake("import time; time.sleep(0.3); return int(sys.argv[1])")
        procs = [subprocess.Popen([sys.executable, str(script), str(n)], cwd=str(self.work),
                                  env=clean_env(self.home)) for n in range(20)]
        self.assertEqual(list(range(20)), [p.wait(timeout=TIMEOUT) for p in procs])
        found = self.lines()  # json.loads of every line
        self.assertEqual(list(range(20)), sorted(r["exit"] for r in found))
        self.assertTrue(all(list(r) == FIELDS for r in found))


class RealRunTests(Case):
    """(e) and (j) with the engine's own scripts."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, capture_output=True)

    def run_script(self, name, *args):
        """The new lines of one run, as {name: line}; at most one line per name."""
        before = len(self.lines())
        self.start(SCRIPTS / name, *args)
        new = self.lines()[before:]
        self.assertEqual(len(new), len({r["name"] for r in new}), new)
        return {r["name"]: r for r in new}

    def test_e_a_script_started_by_another_script_names_it(self):
        handoff = self.tmp / "2026-12-01-x-session.tmp"
        handoff.write_text("# not a full handoff\n", encoding="utf-8")
        new = self.run_script("handoff_state.py", self.repo)
        self.assertEqual({"handoff_state.py": None, "context_budget.py": "handoff_state.py"},
                         {k: r["caller"] for k, r in new.items()})
        self.assertEqual("--line", new["context_budget.py"]["mode"])
        new = self.run_script("handoff_state.py", self.repo, "--resume", handoff)
        self.assertEqual({"handoff_state.py": None, "check_handoff.py": "handoff_state.py"},
                         {k: r["caller"] for k, r in new.items()})
        self.assertEqual({None}, {r["caller"] for r in self.run_script("check_handoff.py", handoff).values()})

    def test_e_the_caller_is_a_known_script_name_or_empty(self):
        script = self.fake("return 0")
        for value, kept in (("handoff_state.py", "handoff_state.py"), ("fake.py", None), ("handoff_state", None),
                            ("", None)):
            with self.subTest(value=value):
                self.start(script, env=clean_env(self.home, **{CALLER: value}))
                self.assertEqual(kept, self.lines()[-1]["caller"])

    def test_j_modes_are_told_apart(self):
        got = [self.run_script(name, *args)[name]["mode"] for name, *args in (
            ("handoff_state.py", self.repo),
            ("handoff_state.py", self.repo, "--resume"),
            ("handoff_state.py", self.repo, "--append-history"),
            ("handoff_state.py", self.repo, "--carry", self.tmp / "none"),
            ("devenv_state.py", "lean", "status"),
            ("devenv_state.py", "lean", "status", "--session", "on"),
            ("devenv_state.py", "lean", "on", "--cwd", self.repo),
            ("devenv_state.py", "dev", "status"),
            ("doctor.py", "dev", "report", "--cwd", self.repo),
            ("doctor.py", "--cwd", self.repo, "dev", "status"),
            ("doctor.py", "--cwd", self.repo, "--python", "/none", "unknown-word"))]
        self.assertEqual(["handoff", "--resume", "--append-history", "--carry", "lean status", "lean status", "lean on",
                          "dev status", "dev report", "dev status", None], got)

    def test_j_a_subcommand_counts_in_its_place_and_an_option_anywhere(self):
        mode = load("usage_log")._mode
        for name, args, value in (
                ("dispatch_check.py", ["order", "x-order.md"], "order"),
                ("dispatch_check.py", ["order", "x", "--dry-run"], "order --dry-run"),
                ("dispatch_check.py", ["order", "--dry-run", "x"], "order --dry-run"),
                ("dispatch_check.py", ["close", "x", "--judged", "C1"], "close"),
                ("dispatch_check.py", ["close", "x", "--abandon", "--reason", "y"], "close --abandon"),
                ("dispatch_check.py", ["plan", "area", "x", "--role", "review"], "plan --role"),
                ("dispatch_check.py", ["orders", "x"], None),
                ("dispatch_check.py", ["--reason", "plan", "close", "x"], "close"),
                ("dispatch_check.py", ["--home", "x", "order", "y", "--dry-run"], "order --dry-run"),
                ("devenv_state.py", ["lean", "status", "--session", "on"], "lean status"),
                ("devenv_state.py", ["lean", "--cwd", "/tmp", "on"], "lean on"),
                ("devenv_state.py", ["lean", "--cwd=/tmp", "on"], "lean on"),
                ("doctor.py", ["--verbose", "dev", "on"], None),  # a limit: `dev` reads as the option's value
                ("lane_ledger.py", ["done", "x", "--note", "table"], "done"),
                ("lane_ledger.py", ["x", "table"], None),
                ("lane_ledger.py", ["settle", "x", "--verdict", "done"], "settle"),
                ("context_budget.py", ["--cwd", "x", "--line"], "--line"),
                ("handoff_state.py", ["x", "--after-all", "--resume"], "--resume"),
                ("handoff_state.py", ["-h"], "handoff"),
                ("handoff_state.py", [], "handoff"),
                ("run_report.py", ["--json"], None)):
            with self.subTest(name=name, args=args):
                self.assertEqual(value, mode(name, args))


class OrderCallerTests(orders.Case):
    def test_e_the_exemption_check_of_an_order_names_it(self):
        dev_mode(self.home)
        orders.ledger_rows(self.top, ("demo-goal", 1, 1), ("demo", 1, 1), ("demo-judge", 1, 1))
        with mock.patch.dict(os.environ, clean_env(self.home), clear=True):
            self.fails(self.order(), "order: demo needs a structure review")
        found = usage_lines(self.home / ".claude" / "state" / "usage")
        self.assertEqual({("dispatch_check.py", "order --dry-run", 6, None),
                          ("review_exempt.py", "check", found[0]["exit"], "dispatch_check.py")},
                         {(r["name"], r["mode"], r["exit"], r["caller"]) for r in found})


class HookTests(gate.Case):
    def test_f_a_main_called_inside_a_hook_leaves_no_line(self):
        home = self.tmp / "home"
        home.mkdir()
        dev_mode(home)
        with mock.patch.dict(os.environ, clean_env(home), clear=True):
            reason = self.denied(self.call("general-purpose", model="opus", effort="high",
                                           prompt="Verdict file: x-judge-verdict.md"))
        self.assertIn("as `rules_layer.py second-judgment` prints it", reason)  # rules_layer.main() ran in the hook
        self.assertFalse((home / ".claude" / "state" / "usage").exists())


def has_main(path):
    """True when the script compares something with the text `__main__` (a docstring that names it does not count)."""
    return any(isinstance(node, ast.Compare) and any(isinstance(part, ast.Constant) and part.value == "__main__"
                                                     for part in (node.left, *node.comparators))
               for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))


def population():
    """The scripts that are run as commands: every one with a `__main__` line that hooks.json does not register."""
    hooks = set(re.findall(r"scripts/(\w+\.py)", (ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8")))
    # improve_find.py writes nothing under ~/.claude, so it leaves no usage record and is not in MODES.
    return [p for p in sorted(SCRIPTS.glob("*.py"))
            if p.name not in hooks and p.name != "improve_find.py" and has_main(p)]


# Runs a script with `-h` and writes the subcommands and the mode flags its parsers were given: subcommand names as
# add_parser got them (some are added in a loop), `<name> <choice>` for a subcommand's own word with fixed choices, the
# choices of a word the top parser itself takes, and the options of a mutually exclusive group that holds only flags
# without a value.
COLLECT = """
import argparse, json, runpy, sys
parsers, groups, every = [], [], []
start = argparse.ArgumentParser.__init__
def seen_start(self, *args, **kwargs):
    start(self, *args, **kwargs)
    every.append(self)
argparse.ArgumentParser.__init__ = seen_start
add_parser, add_group = argparse._SubParsersAction.add_parser, argparse._ActionsContainer.add_mutually_exclusive_group
def seen_parser(self, name, **kwargs):
    parser = add_parser(self, name, **kwargs)
    parsers.append((name, parser))
    return parser
def seen_group(self, **kwargs):
    group = add_group(self, **kwargs)
    groups.append(group)
    return group
argparse._SubParsersAction.add_parser = seen_parser
argparse._ActionsContainer.add_mutually_exclusive_group = seen_group
script, out = sys.argv[1:3]
sys.argv = [script, "-h"]
try:
    runpy.run_path(script, run_name="__main__")
finally:
    words = [name for name, _ in parsers]
    inner = [id(parser) for _, parser in parsers]
    for name, parser in parsers + [("", parser) for parser in every if id(parser) not in inner]:
        for action in parser._actions:
            if not action.option_strings and action.choices and not isinstance(action, argparse._SubParsersAction):
                words += [f"{name} {choice}".strip() for choice in action.choices]
    for group in groups:
        actions = group._group_actions
        if actions and all(action.option_strings and action.nargs == 0 for action in actions):
            words += [action.option_strings[-1] for action in actions]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(words, fh)
"""


def constant_words(path):
    """The words of a table of subcommands kept in a constant (COMMANDS, TAKES)."""
    names = re.findall(r"^(COMMANDS|TAKES) = ", path.read_text(encoding="utf-8"), re.MULTILINE)
    return [word for name in names for word in getattr(load(path.stem, path.parent), name)]


def compared_words(path):
    """The texts a script compares its arguments with by position (`args[0] not in ("check", "apply")`, `rest[:1] ==
    ["--carry"]`, `cmd == ["init-project"]`, and `cmd == "x"` after `cmd = args[0]`), read from the source. The argument
    lists are `sys.argv`, a parameter `argv` and what is assigned from them in the same function; a position is a
    number written in the source (a loop over the arguments, `argv[i]`, reads options). Limit: a script that compares
    its arguments in another way (a dict of functions, `startswith`, `"--x" in rest`, a helper that is given one word)
    is not seen here, and then this test cannot find the missing table value; nor can it when a word compared here is
    in the table only as the second word of a value."""
    words = []

    def fixed(index):
        ends = [index.lower, index.upper] if isinstance(index, ast.Slice) else [index]
        return all(end is None or (isinstance(end, ast.Constant) and isinstance(end.value, int)) for end in ends)

    def strings(node):
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else []
        return [w for item in node.elts for w in strings(item)] if isinstance(node, (ast.List, ast.Tuple, ast.Set)) \
            else []

    for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(function, ast.FunctionDef):
            continue
        known = {"argv"}

        def from_arguments(node):
            return any((isinstance(n, ast.Name) and n.id in known) or
                       (isinstance(n, ast.Attribute) and n.attr == "argv") for n in ast.walk(node))

        nodes = list(ast.walk(function))
        for _ in range(3):  # a list made from a list made from the arguments
            for node in nodes:
                if isinstance(node, ast.Assign) and from_arguments(node.value):
                    known |= {t.id for t in node.targets if isinstance(t, ast.Name)}

        def one_place(node):
            """`args[0]`, or `args[0] if args else None`."""
            if isinstance(node, ast.IfExp):
                return one_place(node.body) or one_place(node.orelse)
            return isinstance(node, ast.Subscript) and fixed(node.slice) and from_arguments(node.value)

        placed = {t.id for node in nodes if isinstance(node, ast.Assign) and one_place(node.value)
                  for t in node.targets if isinstance(t, ast.Name)}
        for node in nodes:
            if not isinstance(node, ast.Compare):
                continue
            parts = [node.left, *node.comparators]
            by_position = any(one_place(p) or (isinstance(p, ast.Name) and p.id in placed) for p in parts)
            whole = any(isinstance(p, ast.Name) and p.id in known for p in parts) and \
                any(isinstance(p, ast.List) for p in parts)
            if by_position or whole:
                words += [w for part in parts for w in strings(part)]
    return [w for w in words if w not in ("-h", "--help")]


class PopulationTests(unittest.TestCase):
    """(g) and (h): every command script leaves its line, and its subcommands are in the table."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.scripts = population()
        self.assertGreater(len(self.scripts), 10)

    def test_g_every_command_script_goes_through_command_and_h_runs_the_same_without_the_module(self):
        bare = self.tmp / "bare" / "scripts"
        bare.mkdir(parents=True)
        for path in SCRIPTS.glob("*.py"):
            if path.name != "usage_log.py":
                (bare / path.name).write_bytes(path.read_bytes())
        for path in self.scripts:
            results = []
            for folder in (SCRIPTS, bare):
                home = self.tmp / "homes" / folder.parent.name / path.stem
                work = home / "work"
                work.mkdir(parents=True)
                dev_mode(home)
                proc = subprocess.run([sys.executable, str(folder / path.name), "-h"], stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, encoding="utf-8", cwd=str(work),
                                      env=clean_env(home), timeout=TIMEOUT)
                found = [(r["name"], r["exit"]) for r in usage_lines(home / ".claude" / "state" / "usage")]
                results.append([proc.returncode] + [text.replace(str(folder), "S").replace(str(home), "H")
                                                    for text in (proc.stdout, proc.stderr)])
                with self.subTest(script=path.name, module=folder is SCRIPTS):
                    self.assertEqual([(path.name, proc.returncode)] if folder is SCRIPTS else [], found,
                                     f"{path.name}: its `__main__` line must call main through usage_log.command")
            with self.subTest(script=path.name):
                self.assertEqual(results[0], results[1])

    def collected(self, path):
        """{way: words} of the three ways of collecting a script's subcommands."""
        home = self.tmp / "home"
        home.mkdir(exist_ok=True)
        out = self.tmp / f"{path.stem}.json"
        subprocess.run([sys.executable, "-c", COLLECT, str(path), str(out)], stdin=subprocess.DEVNULL,
                       capture_output=True, cwd=str(home), env=clean_env(home), timeout=TIMEOUT)
        return {"argparse": json.loads(out.read_text(encoding="utf-8")), "constant": constant_words(path),
                "compared": compared_words(path)}

    @staticmethod
    def missing(ways, values):
        """The collected (way, word) pairs that the table row `values` does not have."""
        single, first = {word for value in values for word in value.split()}, {value.split()[0] for value in values}
        return [(way, word) for way, words in ways.items() for word in words  # `compared` gives second words alone too
                if word not in (values if " " in word else single if way == "compared" else first)]

    def test_g_a_subcommand_added_to_a_copy_is_found_missing(self):  # F4
        modes = load("usage_log").MODES
        copies = self.tmp / "copies"
        copies.mkdir()
        for name, old, new, found in (
                ("records_move.py", '    if len(args) != 2 or args[0] not in ("check", "apply"):\n',
                 '    cmd = args[0]\n    if cmd == "prune":\n        return OK\n', [("compared", "prune")]),
                ("records_move.py", '    if len(args) != 2 or args[0] not in ("check", "apply"):\n',
                 '    cmd = args[0] if args else None\n    if cmd in ("prune", "check"):\n        return OK\n',
                 [("compared", "prune")]),
                ("devenv_state.py", '    dev = sub.add_parser("dev")\n', '    sub.add_parser("status")\n',
                 [("argparse", "status")]),  # in the table only as a second word
                ("context_budget.py", '    ap.add_argument("--cwd", default=None)\n',
                 '    ap.add_argument("command", nargs="?", choices=("show", "prune"))\n',
                 [("argparse", "show"), ("argparse", "prune")])):
            with self.subTest(name=name, new=new):
                text = (SCRIPTS / name).read_text(encoding="utf-8")
                self.assertEqual(1, text.count(old))
                (copies / name).write_text(text, encoding="utf-8")
                self.assertEqual([], self.missing(self.collected(copies / name), modes[name]))
                (copies / name).write_text(text.replace(old, new + old), encoding="utf-8")
                self.assertEqual(found, self.missing(self.collected(copies / name), modes[name]))

    def test_g_every_subcommand_is_in_the_table(self):
        """The three ways of collecting run over every script of the population, so a new script is covered whichever
        way it reads its arguments."""
        modes = load("usage_log").MODES
        self.assertEqual([p.name for p in self.scripts], sorted(modes),
                         "every command script has a row in MODES (an empty one when it has no subcommand)")
        totals = {"argparse": 0, "constant": 0, "compared": 0}
        for path in self.scripts:
            ways = self.collected(path)
            for way, words in ways.items():
                totals[way] += len(words)
            with self.subTest(script=path.name):
                self.assertEqual([], self.missing(ways, modes[path.name]))
            source = path.read_text(encoding="utf-8")
            for word in {w for value in modes[path.name] for w in value.split()}:  # one the script knows no more
                with self.subTest(script=path.name, table=word):
                    self.assertIn(f'"{word}"', source)
        self.assertTrue(all(totals.values()), f"a way of collecting finds nothing any more: {totals}")

    def test_g_a_value_with_two_words_stands_before_its_first_word_alone(self):
        for name, values in load("usage_log").MODES.items():
            for at, value in enumerate(values):
                self.assertNotIn(value.split()[0], values[:at] if " " in value else (), f"{name}: {value}")


class ModuleTests(unittest.TestCase):
    def test_the_module_offers_three_functions(self):
        tree = ast.parse((SCRIPTS / "usage_log.py").read_text(encoding="utf-8"))
        self.assertEqual({"command", "record", "verdict"}, {n.name for n in tree.body if isinstance(n, ast.FunctionDef)
                                                            and not n.name.startswith("_")})

    def test_the_test_runner_turns_the_record_off_and_keeps_a_given_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "root"
            (root / "tests").mkdir(parents=True)
            (root / "tests" / "test_one.py").write_text(
                "import os, unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                f"        print('value=' + os.environ['{SWITCH}'])\n", encoding="utf-8")
            home = root.parent / "home"
            home.mkdir()
            for extra, value in (({}, "off"), ({SWITCH: "/given"}, "/given")):
                log = root.parent / f"{value.strip('/')}.log"
                proc = subprocess.run([sys.executable, str(SCRIPTS / "test_runner.py"), "--root", str(root), "--log",
                                       str(log)], capture_output=True, text=True, encoding="utf-8",
                                      env=clean_env(home, **extra), timeout=TIMEOUT)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"value={value}\n", (Path(f"{log}.d") / "test_one.py.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
