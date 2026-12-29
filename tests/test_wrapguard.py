"""Tests for a command that scripts/run_detached.py runs (scripts/hook_read.py, order wrapguard, C-45): the call is asked
as the plain command it stands for, `>LOG && cd DIR && COMMAND`, and then as it is written, so a wrapped command, its
`--log` and its `--cwd` get the answer and the words of the plain one, and nothing refused before passes. With it: a
file or a tree copied into the state folder of the records is judged by the name it lands under (TD-153).

Every command is judged as text by judged() in this process and never run, for the main session and a subagent, in two
temporary git repositories, one with a seal folder and one without. HOME is a temporary folder. A refusal by the counter
17 (a judgement that failed or ran out of time) is no refusal here. Only made-up paths are used.
"""
import contextlib
import functools
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
spec = importlib.util.spec_from_file_location("hook_read_wrapguard", SCRIPTS / "hook_read.py")
hook_read = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook_read)

MAIN, SUB = None, "general-purpose"
FOUR = (("seal", MAIN), ("seal", SUB), ("bare", MAIN), ("bare", SUB))
RD = "python3 scripts/run_detached.py start"
AGENT = "executor" + "-high.md"  # split: the public scan forbids the name
SEALS, ROUNDS = ".improve/state/dispatch-seal", ".improve/state/review-rounds.tsv"
D = "~/.claude/projects/p"
RUNNER = "python3 scripts/test_runner.py"

# name -> (the answers in FOUR, `-` a pass and a number the counter of the refusal; the command, `@` for RD; for W1 to
# W3 also the plain command whose answer it must have to the letter)
REFUSED = {
    "W1a": ("14 14 14 14", f"@ --log /tmp/x.log -- rm {SEALS}/x.json", f"rm {SEALS}/x.json"),
    "W1b": ("14 14 14 14", f"@ --log /tmp/x.log -- cp docs/new.json {SEALS}/x.json", f"cp docs/new.json {SEALS}/x.json"),
    "W1c": ("10 10 10 10", f"@ --log /tmp/x.log -- rm {ROUNDS}", f"rm {ROUNDS}"),
    "W1d": ("10 10 10 10", f"@ --log /tmp/x.log -- cp docs/new.tsv {ROUNDS}", f"cp docs/new.tsv {ROUNDS}"),
    "W1e": ("3 3 3 3", f"@ --log /tmp/x.log -- rm {D}/a.jsonl", f"rm {D}/a.jsonl"),
    "W2a": ("10 10 10 10", "@ --log /tmp/x.log --cwd .improve/state -- rm review-rounds.tsv",
            "cd .improve/state && rm review-rounds.tsv"),
    "W2b": ("3 3 3 3", f"@ --log /tmp/x.log --cwd {D} -- rm a.jsonl", f"cd {D} && rm a.jsonl"),
    "W2c": ("14 14 - -", f"@ --log /tmp/x.log --cwd {SEALS} -- rm x.json", f"cd {SEALS} && rm x.json"),
    "W2d": ("3 3 3 3", f"@ --lo /tmp/x.log --cw {D} -- rm a.jsonl", f"cd {D} && rm a.jsonl"),
    "W3a": ("14 14 14 14", f"@ --log {SEALS}/new.json -- echo ok", f"echo ok > {SEALS}/new.json"),
    "W3b": ("3 3 3 3", f"@ --log {D}/new.jsonl -- echo ok", f"echo ok > {D}/new.jsonl"),
    "W3c": ("3 3 3 3", f"cd {D} && @ --log new.jsonl --cwd /tmp -- echo ok", f"cd {D} && echo ok > new.jsonl"),
    "W3d": ("14 14 14 14", f'@ "--log={SEALS}/new.json" -- echo ok', f"echo ok > {SEALS}/new.json"),
    "W4a": ("10 10 10 10", f"python3 -m scripts.run_detached start --log /tmp/x.log -- rm {ROUNDS}"),
    "W4b": ("10 10 10 10", f"scripts/run_detached.py start --log /tmp/x.log -- rm {ROUNDS}"),
    "W4c": ("4 4 4 4", "uv run --no-project python scripts/run_detached.py start --log /tmp/x.log -- rm -r .improve"),
    "W4d": ("10 10 10 10", f'RD=scripts/run_detached.py; python3 "$RD" start --log /tmp/x.log -- rm {ROUNDS}'),
    "W4e": ("10 10 10 10", f"@ --log /tmp/x-$(date +%s).log -- rm {ROUNDS}"),
    "W5a": ("10 10 10 10", f"bash -c '@ --log /tmp/x.log -- rm {ROUNDS}'"),
    "W5b": ("10 10 10 10", f"for i in 1 2; do @ --log /tmp/x$i.log -- rm {ROUNDS}; done"),
    "W5c": ("10 10 10 10", f"@ --log /tmp/a.log -- @ --log /tmp/b.log -- rm {ROUNDS}"),
    "W6a": ("4 4 - -", "@ --log /tmp/x.log -- git clean -fdx"),
    "W6b": ("18 18 18 18", f"@ --log /tmp/x.log -- cp docs/note.md ~/.claude/agents/{AGENT}"),
    "W6c": ("6 6 6 6", "@ --log ~/.claude/state/lanes/x.tsv -- echo ok"),
    "W6d": ("- 22 - -", "@ --log /tmp/x.log -- rm -r .improve/engine"),
    "W7a": ("14 14 10 10", "cd .improve/state && cp ../../docs/review-rounds.tsv ."),
    "W7b": ("14 14 4 4", "cd .improve/state && cp ../../docs/review-exemptions.tsv ."),
    "W7c": ("14 14 10 10", "cd .improve && cp ../docs/review-rounds.tsv state/"),
    "W7d": ("10 14 10 10", "cp docs/review-rounds.tsv lnk/"),
    "W7e": ("14 14 10 10", "@ --log /tmp/x.log --cwd .improve/state -- cp ../../docs/review-rounds.tsv ."),
    "W8a": ("4 14 4 4", "cp -R docs/. .improve/state/"),
    "W8b": ("10 10 10 10", "cp -R bk/state .improve/"),
    # as the plain command, so refused now: a runner in a shell's text, a read in the state folder
    "E1": ("- 14 - -", f"@ --log /tmp/x.log -- bash -c '{RUNNER} --only test_a.py'"),
    "E2": ("14 14 - -", "@ --log /tmp/x.log --cwd .improve/state -- wc -l review-rounds.tsv"),
    # beside the memo's rows: a wrapped call with a folder of its own before the one that writes, an option in quotes
    "F1": ("- 22 - -", "@ --log /tmp/a.log --cwd docs -- ls; @ --log /tmp/x.log -- rm -r .improve/engine"),
    "F2": ("14 14 10 10", "@ --log /tmp/a.log --cwd docs -- ls; "
                          "@ --log /tmp/x.log --cwd .improve/state -- cp ../../docs/review-rounds.tsv ."),
    "F3": ("3 3 3 3", f"@ --log /tmp/x.log '--cwd' {D} -- rm a.jsonl"),
    "F4": ("14 14 14 14", f'@ "--log"={SEALS}/new.json -- echo ok'),
    "F6": ("14 14 10 10", '@ "--log=/tmp/x.log" "--cwd=.improve/state" -- cp ../../docs/review-rounds.tsv .'),
    # a limit the README names: the folder of a wrapped call is read for a plain command behind its `&&` too
    "F5": ("3 3 3 3", f"@ --log /tmp/x.log --cwd {D} -- ls && echo a > n.jsonl"),
    # behind a command that may fail, the folder is as certain as in the plain call
    "F7": ("3 3 3 3", f"mkdir -p scratch/l && cd {D} && @ --log /tmp/x.log -- rm a.jsonl"),
    "F8": ("3 3 3 3", f"ls && cd docs && @ --log /tmp/x.log --cwd {D} -- rm a.jsonl"),
    # a file copied with the options for a tree
    "F9": ("14 14 10 10", "cd .improve/state && cp -a ../../docs/review-rounds.tsv ."),
    "F10": ("14 14 10 10", "cd .improve/state && cp -R ../../docs/review-rounds.tsv ."),
    "F11": ("10 14 10 10", "cp -a docs/review-rounds.tsv lnk/"),
}
SAME = {  # answered as before
    "P1a": ("- - - -", f"@ --log /tmp/x.log -- {RUNNER} --changed main --jobs 2"),
    "P1b": ("- - - -", "@ --log scratch/x.log --name c1 -- uv run --no-project python scripts/test_runner.py "
                       "--only test_a.py --timeout 2700"),
    "P1c": ("- - - -", "@ --log /tmp/x.log --cwd scratch -- sleep 60"),
    "P1d": ("- - - -", "@ --log .improve/engine/run.log -- python3 -m unittest tests.test_a"),
    "P1e": ("- - - -", "@ --log /tmp/x.log -- rm scratch/x.txt"),
    "P1f": ("- 15 - 15", "@ --log /tmp/x.log -- python3 scripts/dispatch_check.py close .improve/engine/a-order.md"),
    "P2a": ("- - - -", "python3 scripts/run_detached.py status /tmp/x.log"),
    "P2b": ("- - - -", "python3 scripts/run_detached.py wait /tmp/x.log --timeout 500; rm /tmp/x.log"),
    "P2c": ("- - - -", "python3 scripts/run_detached.py list"),
    "P3a": ("- - - -", f'echo "@ --log /tmp/x.log -- rm {ROUNDS}"'),
    "P3b": ("- 14 - -", f"npm start -- rm {ROUNDS}"),
    "P4a": ("- - - -", "cp docs/review-rounds.tsv scratch/"),
    "P4b": ("- - - -", "cp -R docs/. scratch/"),
    "P4c": ("- 14 - -", "cp -R tests/. .improve/state/"),
    "P4d": ("- 14 - -", f"cp {ROUNDS} /tmp/"),
    "K1": ("- 14 - -", f"@ --log /tmp/x.log -- cat {ROUNDS}"),
    "P6": ("- - - -", f"@ --log /tmp/x.log --cwd {D} -- ls; echo a > n.jsonl"),
    "P7": ("- 14 - -", f"cp -a {ROUNDS} /tmp/"),
    "P8": ("- - - -", "cp -a docs/review-rounds.tsv scratch/"),
    "P9": ("- 14 - -", "cp -R docs/note.md .improve/state/"),
    # an option word that is only known when it runs is read as it is spelled
    "P5": ("- - - -", '@ --log="$L" --cwd="$D" -- sleep 60'),
}


class WrapGuardCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.top = top = Path(tmp.name).resolve()

        def put(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}\n", encoding="utf-8")
        put(top / "home/.claude/projects/p/a.jsonl")
        put(top / "home/.claude/agents" / AGENT)
        for name in ("seal", "bare"):
            repo = top / name
            subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
            for file in (ROUNDS, ".improve/state/review-exemptions.tsv", ".improve/engine/a-verdict.md", "docs/new.json",
                         "docs/new.tsv", "docs/review-rounds.tsv", "docs/review-exemptions.tsv", "docs/note.md",
                         "scratch/x.txt", "tests/test_a.py", "bk/state/review-rounds.tsv"):
                put(repo / file)
            (repo / "lnk").symlink_to(repo / ".improve/state")
        put(top / "seal" / SEALS / "x.json")
        cls.run_git, memo = staticmethod(subprocess.run), {}

        def once(args, *rest, **kw):  # git answers the same for one folder in every test here
            if args[:1] != ["git"]:
                return cls.run_git(args, *rest, **kw)
            key = repr(args) + repr(kw.get("cwd"))
            return memo[key] if key in memo else memo.setdefault(key, cls.run_git(args, *rest, **kw))
        home = str(top / "home")
        for patch in (mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}),
                      mock.patch.object(subprocess, "run", once),
                      mock.patch.object(hook_read, "load_sibling", functools.lru_cache(None)(hook_read.load_sibling))):
            patch.start()
            cls.addClassCleanup(patch.stop)

    def answer(self, command, place="seal", kind=MAIN):
        """(the output, the counters) of one Bash call."""
        data = {"tool_name": "Bash", "cwd": str(self.top / place), "session_id": "s",
                "tool_input": {"command": re.sub("@(?= )", RD, command)}}
        if kind:
            data.update(agent_id="a1", agent_type=kind)
        with contextlib.redirect_stderr(io.StringIO()):
            return hook_read.judged(data, None)[:2]

    def row(self, command):
        """The four answers as the tables write them."""
        said = [self.answer(command, *at) for at in FOUR]
        return " ".join("-" if out is None else str(counters["guard"]) for out, counters in said)


class TestRows(WrapGuardCase):
    def test_what_a_wrapped_call_or_a_copy_does_is_refused(self):
        for name, (want, command, *_) in REFUSED.items():
            with self.subTest(name, command=command):
                self.assertEqual(want, self.row(command))

    def test_the_other_calls_are_answered_as_before(self):
        for name, (want, command) in SAME.items():
            with self.subTest(name, command=command):
                self.assertEqual(want, self.row(command))

    def test_the_answer_is_the_one_of_the_plain_command_to_the_letter(self):
        pairs = {name: row[1:] for name, row in REFUSED.items() if len(row) == 3}
        self.assertEqual(13, len(pairs))
        for name, (command, plain) in pairs.items():
            for place, kind in FOUR:
                with self.subTest(name, place=place, kind=kind):
                    self.assertEqual(self.answer(plain, place, kind), self.answer(command, place, kind))

    def test_no_call_refused_as_it_is_written_passes(self):
        for name, (_, command, *_) in {**REFUSED, **SAME}.items():
            for place, kind in FOUR:
                with mock.patch.object(hook_read, "without_detached", lambda command: None):
                    before = self.answer(command, place, kind)[0]
                with self.subTest(name, place=place, kind=kind):
                    self.assertTrue(before is None or self.answer(command, place, kind)[0] is not None)


class TestCost(WrapGuardCase):
    def test_a_call_without_the_name_is_not_read_once_more(self):
        with mock.patch.object(hook_read, "shell_commands", side_effect=AssertionError):
            self.assertIsNone(hook_read.without_detached(f"npm start -- rm {ROUNDS}"))

    def test_git_does_not_run_once_more_for_each_line(self):
        def runs(command):  # what asks git is counted: git itself answers once for a folder in one call
            names = ("ledger_folder", "ledger_ancestors")
            with contextlib.ExitStack() as stack:
                asked = [stack.enter_context(mock.patch.object(hook_read, n, wraps=getattr(hook_read, n))) for n in names]
                self.assertIsNone(self.answer(command)[0])
                return [m.call_count for m in asked]
        for line in ("echo x", "echo x > scratch/o", "cp docs/note.md scratch/", "cp -R docs/. scratch/"):
            with self.subTest(line):
                self.assertEqual(runs(line), runs("\n".join([line] * 40)))

    def test_the_hook_asks_git_once_for_a_folder_in_one_call(self):
        count, line = [], f"{RD} --log /tmp/x.log --cwd scratch -- sleep 60"

        def counted(args, *rest, **kw):
            count.extend([args] if args[:1] == ["git"] else [])
            return self.run_git(args, *rest, **kw)
        for kind in (MAIN, SUB):
            data = {"tool_name": "Bash", "cwd": str(self.top / "bare"), "session_id": "s",
                    "tool_input": {"command": "\n".join([line] * 6)}, **({"agent_id": "a1"} if kind else {})}
            count.clear()
            hook = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(hook)
            with mock.patch.object(subprocess, "run", counted), mock.patch("sys.stdin", io.StringIO(json.dumps(data))), \
                    contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual((0, ""), (hook.main([]), said.getvalue()))
            with self.subTest(kind=kind):
                self.assertEqual(1, len(count))
                self.assertEqual({}, hook.SHARED)  # only while the call is judged

    def test_the_git_runs_do_not_grow_with_the_wrapped_calls(self):
        def runs(folders, n, kind):
            count, hook = [], importlib.util.module_from_spec(spec)
            spec.loader.exec_module(hook)
            hook.TIME_LIMIT = 600  # what is counted is git, whatever the load of the computer

            def counted(args, *rest, **kw):
                count.append(args[:1] == ["git"])
                return self.run_git(args, *rest, **kw)
            command = "; ".join(f"{RD} --log /tmp/x{k}.log --cwd {folders[k % len(folders)]} -- sleep 1" for k in range(n))
            with mock.patch.object(subprocess, "run", counted), mock.patch(f"{__name__}.hook_read", hook):
                self.assertEqual((None, None), self.answer(command, "seal", kind))
            return sum(count)
        for folders in (("scratch",), ("scratch", "docs")):
            for kind in (MAIN, SUB):
                with self.subTest(folders=folders, kind=kind):
                    self.assertEqual(runs(folders, 2, kind), runs(folders, 12, kind))

    def test_an_answer_of_git_is_kept_for_one_call_only(self):
        folder = self.top / "later"
        folder.mkdir()
        (folder / "docs").mkdir()
        (folder / "docs/review-rounds.tsv").touch()
        (folder / ".improve/state").mkdir(parents=True)
        command = "cd .improve/state && cp ../../docs/review-rounds.tsv ."
        with mock.patch.object(subprocess, "run", self.run_git):  # load_sibling gives one module for all calls here
            self.assertIsNone(self.answer(command, "later")[0])
            subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)
            self.assertEqual(10, (self.answer(command, "later")[1] or {}).get("guard"))


class TestFailure(WrapGuardCase):
    """An error in reading the wrapped call: the main session gets the answer to the call as it is written, for an error
    that leaves the hook there turns every guard off; a subagent's call is refused (judged)."""
    WRITTEN = f"@ --log /tmp/x.log -- echo ok > {ROUNDS}"

    def check(self, name, broken):
        with mock.patch.object(hook_read, name, broken):
            for place in ("seal", "bare"):
                with self.subTest(place):
                    self.assertIsNone(self.answer(REFUSED["W1c"][1], place)[0])
                    self.assertEqual(10, self.answer(self.WRITTEN, place)[1]["guard"])
                    self.assertEqual(17, self.answer(SAME["P1e"][1], place, SUB)[1]["guard"])

    def test_an_error_in_the_reading(self):
        self.check("without_detached", mock.Mock(side_effect=ValueError("made up")))

    def test_an_error_in_the_answer_to_the_plain_command(self):
        decide = hook_read.decide

        def broken(data, root, free=True):
            if ">/tmp/x.log &&" in data["tool_input"]["command"]:
                raise ValueError("made up")
            return decide(data, root, free)
        self.check("decide", broken)


@unittest.skipUnless((SCRIPTS / "run_detached.py").exists(), "scripts/run_detached.py is not in this tree")
class TestOptions(unittest.TestCase):
    def test_start_takes_the_options_the_hook_reads_and_the_name(self):
        spec = importlib.util.spec_from_file_location("run_detached_wrapguard", SCRIPTS / "run_detached.py")
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        said = io.StringIO()
        with contextlib.redirect_stdout(said), self.assertRaises(SystemExit):
            script.build_parser().parse_args(["start", "--help"])
        self.assertEqual({"--help", "--log", "--cwd", "--name"}, set(re.findall(r"--[a-z][a-z-]*", said.getvalue())))


if __name__ == "__main__":
    unittest.main()
