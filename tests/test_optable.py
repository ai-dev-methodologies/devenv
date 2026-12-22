"""Tests for memo optable D1 to D3 of scripts/hook_read.py: the subagent closed allow list reads the options of
`python` and `uv run` with a closed table (option_reading), so an option's value, code text or a module name is no
script word and an option outside the table refuses the call with the kind `option not in the table (<option>)`; a
bare `timeout <number>` at the head of a segment is taken off as `nice` is (`timeout <number> S` is judged as `S`);
closed_names also reads a script word after the values of `-W`, `-X` and `--check-hash-based-pycs`. The removal
guards 4 and 10, sed and a test runner's `--log` run as a `-m` module are judged as at the parent commit 4e29d21
(order change 7: D4 and those tightenings left this unit).

Every test calls the functions in this process, in a temporary git repository with `.improve/state/dispatch-seal`,
HOME pointed at a temporary folder and the process in the repository's folder. The expected values are written out
here, not taken from the implementation. Only made-up paths are used. This module imports no other test module.
"""
import functools
import importlib.util
import os
import string
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_optable", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
# the phrase of the fixed refusal text that names the accepted options and prefixes (memo D3)
PHRASE = ("a test run (python -m unittest; before the script, python takes only -I, -B, -u and `uv run` only "
          "--no-project, --frozen, --directory, --python or -p with a version; a `nice` or `timeout <number>` prefix "
          "is allowed)")  # fix pass 1 (order change 1): the smaller uv table
R = "uv run --no-project python scripts/test_runner.py --root ."
RUN = "scripts/test_runner.py --root ."
V = ".improve/engine/x-verdict.md"
W = f"cp /tmp/v {V}"  # a write of evidence
AGENT, SESSION = "a0123456789abcdef", "00000000-0000-4000-8000-000000000001"
SCRIPT, CODE, UNKNOWN, MODULE = "script", "code or stdin", "unknown option", "module"


def make_project(top):
    """A git repository under `top` with the seal folder and the review tables; returns (root, home, proj)."""
    root, home, proj = top / "root", top / "home", top / "proj"
    for d in (root / "agents", home, proj):
        d.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    state = proj / ".improve" / "state"
    for d in (state / "dispatch-seal", proj / ".improve" / "engine", proj / "notes", proj / "src", proj / "build"):
        d.mkdir(parents=True)
    (state / "review-rounds.tsv").write_text("k\t1\n", encoding="utf-8")
    (state / "review-running.tsv").write_text("", encoding="utf-8")
    return root, home, proj


def ask_once(case):
    """For the tests of `case`: git answers the same for one folder all through them and a sibling script loads the same,
    so each is asked once (hundreds of judgements take seconds and not minutes)."""
    real, answers = subprocess.run, {}

    def once(args, *rest, **kw):
        key = repr((args, rest, kw))
        if args[:1] != ["git"]:
            return real(args, *rest, **kw)
        return answers[key] if key in answers else answers.setdefault(key, real(args, *rest, **kw))
    for patch in (mock.patch.object(subprocess, "run", once),
                  mock.patch.object(hook_read, "load_sibling", functools.lru_cache(None)(hook_read.load_sibling))):
        patch.start()
        case.addClassCleanup(patch.stop)


class InProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root, cls.home, cls.proj = make_project(Path(tmp.name).resolve())
        ask_once(cls)
        env = mock.patch.dict(os.environ, {"HOME": str(cls.home), "USERPROFILE": str(cls.home)})
        env.start()
        cls.addClassCleanup(env.stop)
        here = os.getcwd()
        os.chdir(cls.proj)
        cls.addClassCleanup(os.chdir, here)

    def data(self, command, subagent=True):
        data = {"session_id": SESSION, "cwd": str(self.proj), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command}, "tool_use_id": "toolu_1"}
        if subagent:
            data.update(agent_id=AGENT, agent_type="general-purpose")
        return data

    def closed(self, command):
        return hook_read.closed_out(command, self.data(command), str(self.root))

    def decided(self, command, subagent=True):
        """(decision, guard, the text after `Refused here: ` without its full stop or None) of one Bash call."""
        out, counters, _ = hook_read.decide(self.data(command, subagent), str(self.root))
        spec = (out or {}).get("hookSpecificOutput") or {}
        reason = spec.get("permissionDecisionReason") or ""
        tail = reason.split(" Refused here: ", 1)[1][:-1] if " Refused here: " in reason else None
        return spec.get("permissionDecision") or "allow", (counters or {}).get("guard"), tail

    def read_uv(self, words):
        return hook_read.option_reading(words, "uv")


class TestPythonOptionTable(unittest.TestCase):
    """D1: the python table, every ASCII letter and digit alone, at the front of a bundle and at its back."""

    def expected(self, letter, place):
        if letter in "IBu":  # no value
            return (SCRIPT, "x.py", [])
        if letter == "c":
            return (CODE, None, [])
        if letter == "m":
            if place == "alone":
                return (MODULE, "x.py", [])
            if place == "front":
                return (MODULE, "I", ["x.py"])
            return (CODE, None, [])  # an `m` after other letters of a bundle: no module (the narrower reading)
        return (UNKNOWN, "-" + letter, [])

    def test_every_letter_and_digit_in_each_place(self):
        rows = 0
        for letter in string.ascii_letters + string.digits:
            for place, word in (("alone", f"-{letter}"), ("front", f"-{letter}I"), ("back", f"-I{letter}")):
                with self.subTest(word=word):
                    self.assertEqual(self.expected(letter, place),
                                     hook_read.option_reading([word, "x.py"], "python"))
                rows += 1
        self.assertEqual(186, rows)

    def test_option_values_and_ends(self):
        rows = (
            (["-X", "test_runner.py", "scripts/records.py", "add", "x"], (UNKNOWN, "-X", [])),
            (["-W", "/x/tests/test_a.py", "scripts/records.py"], (UNKNOWN, "-W", [])),
            (["-X", "scripts/records.py", "add"], (UNKNOWN, "-X", [])),
            (["-Xdev", "test_runner.py"], (UNKNOWN, "-X", [])),
            (["-BX", "dev", "test_runner.py"], (UNKNOWN, "-X", [])),
            (["-BW", "x", "test_runner.py"], (UNKNOWN, "-W", [])),
            (["--check-hash-based-pycs", "always", "test_runner.py"], (UNKNOWN, "--check-hash-based-pycs", [])),
            (["--version"], (UNKNOWN, "--version", [])),
            (["--help=x", "y.py"], (UNKNOWN, "--help", [])),
            (["-Bc", "/x/tests/test_a.py", "scripts/records.py"], (CODE, None, [])),
            (["-c", "print(1)", "test_runner.py"], (CODE, None, [])),
            (["-", "test_runner.py"], (CODE, None, [])),
            (["-mreview_rounds", "status"], (MODULE, "review_rounds", ["status"])),
            (["-m", "unittest", "tests.test_a"], (MODULE, "unittest", ["tests.test_a"])),
            (["-I", "-m", "py_compile", "a.py"], (MODULE, "py_compile", ["a.py"])),
            (["-Bm", "unittest"], (CODE, None, [])),
            (["--", "test_runner.py", "--root", "."], (SCRIPT, "test_runner.py", ["--root", "."])),
            (["-I", "--", "-x.py"], (SCRIPT, "-x.py", [])),
            (["--"], (CODE, None, [])),
            (["-I"], (CODE, None, [])),  # options with no script
            (["-I", "-B", "-u"], (CODE, None, [])),
            ([], (CODE, None, [])),
            (["-m"], (CODE, None, [])),  # an end form with nothing after it
            (["-I", "-c"], (CODE, None, [])),
            (["-B", "-X"], (UNKNOWN, "-X", [])),
            (["-IB", "test_runner.py", "--root", "."], (SCRIPT, "test_runner.py", ["--root", "."])),
            (["-u", "/x/tests/test_a.py"], (SCRIPT, "/x/tests/test_a.py", [])),
        )
        for words, want in rows:
            with self.subTest(words=words):
                self.assertEqual(want, hook_read.option_reading(words, "python"))


class TestUvOptionTable(InProject):
    """D1: the uv table, each option in both forms, options outside it, the version check, the guarded cache."""

    def test_each_option_in_both_forms(self):
        rows = (
            (["--no-project", "python", "x.py"], (SCRIPT, "python", ["x.py"])),
            (["--frozen", "python", "x.py"], (SCRIPT, "python", ["x.py"])),
            (["--no-project=1", "python", "x.py"], (UNKNOWN, "--no-project", [])),
            (["--frozen=1", "python", "x.py"], (UNKNOWN, "--frozen", [])),
        )
        for option, value in (("--directory", "/tmp/w"), ("--python", "3.11")):
            rows += (([option, value, "python3", "x.py"], (SCRIPT, "python3", ["x.py"])),
                     ([f"{option}={value}", "python3", "x.py"], (SCRIPT, "python3", ["x.py"])),
                     ([option], (UNKNOWN, option, [])))  # a value option with no word after it
        # fix pass 1 (order change 1): the five options out of the table, in both forms
        for option, value in (("--project", "/tmp/p"), ("--with", "x"), ("--cache-dir", "/tmp/y"),
                              ("--index", "/tmp/i"), ("--reinstall-package", "x")):
            rows += (([option, value, "python3", "x.py"], (UNKNOWN, option, [])),
                     ([f"{option}={value}", "python3", "x.py"], (UNKNOWN, option, [])),
                     ([option], (UNKNOWN, option, [])))
        rows += (
            (["-p3.13", "python", "x.py"], (SCRIPT, "python", ["x.py"])),
            (["-p", "3.13", "python", "x.py"], (SCRIPT, "python", ["x.py"])),
            (["-p", "/tmp/x/py", "python", "x.py"], (UNKNOWN, "-p", [])),
            (["-p/tmp/x/py", "python", "x.py"], (UNKNOWN, "-p", [])),
            (["-p=3.13", "python", "x.py"], (UNKNOWN, "-p", [])),
            (["--python=3.11.9", "python", "x.py"], (SCRIPT, "python", ["x.py"])),
            (["--python=python3", "python", "x.py"], (UNKNOWN, "--python", [])),
            (["--python", "/tmp/x/py", "python", "x.py"], (UNKNOWN, "--python", [])),
            (["--python", "3.", "python", "x.py"], (UNKNOWN, "--python", [])),
            (["-p"], (UNKNOWN, "-p", [])),
            (["--offline", "python", "x.py"], (UNKNOWN, "--offline", [])),
            (["--no-sync", "python", "x.py"], (UNKNOWN, "--no-sync", [])),
            (["--isolated", "python", "x.py"], (UNKNOWN, "--isolated", [])),
            (["--env-file", "x", "python", "x.py"], (UNKNOWN, "--env-file", [])),
            (["--env-file=x", "python", "x.py"], (UNKNOWN, "--env-file", [])),
            (["-q", "python", "x.py"], (UNKNOWN, "-q", [])),
            (["-qp", "3.13", "python", "x.py"], (UNKNOWN, "-q", [])),
            (["--", "python", "x.py"], (UNKNOWN, "--", [])),
            (["--index", "python3", "/x/tests/test_a.py", "x"], (UNKNOWN, "--index", [])),
            (["--directory", "/tmp/w", "--frozen", "-p", "3.12", "python", "x.py"], (SCRIPT, "python", ["x.py"])),
            (["--no-project", "--no-project", "x.py"], (SCRIPT, "x.py", [])),
            (["--no-project"], (CODE, None, [])),
            ([], (CODE, None, [])),
            (["--cache-dir", ".improve/state", "python", "x.py"], (UNKNOWN, "--cache-dir", [])),
            (["--cache-dir=.improve/state", "python", "x.py"], (UNKNOWN, "--cache-dir", [])),
            (["--cache-dir=/tmp/test_runner.py", "python", "x.py"], (UNKNOWN, "--cache-dir", [])),
        )
        for words, want in rows:
            with self.subTest(words=words):
                self.assertEqual(want, self.read_uv(words))
        self.assertGreaterEqual(len(rows), 50)


# (command, the text after `Refused here: ` or None for a pass), the lines of the memo's "calls whose judgement
# changes" and "unchanged"
TIGHTENED = (  # passed at the parent, refused now
    ("python3 -X test_runner.py scripts/records.py add x", "option not in the table (-X)"),
    ("python3 -W test_runner.py scripts/records.py add x", "option not in the table (-W)"),
    ("uv run --index python3 /x/tests/test_a.py scripts/records.py add x", "option not in the table (--index)"),
    ("python3 -Bc /x/tests/test_a.py scripts/records.py add x", "known program in a form not on the list (python3)"),
    ("python3 -Im scripts/test_runner.py --root .", "known program in a form not on the list (python3)"),
    ('python3 -X dev "$E" add x', "option not in the table (-X)"),
    ('python3 -W error "$E" add x', "option not in the table (-W)"),
    ('python3 -BX dev "$E" add x', "option not in the table (-X)"),
    ('python3 --check-hash-based-pycs always "$E" add x', "option not in the table (--check-hash-based-pycs)"),
)
VERSIONS = (  # `--python` or `-p` whose value is no version
    (f"uv run --python /tmp/x/py python {RUN}", "option not in the table (--python)"),
    (f"uv run --python=python3 python {RUN}", "option not in the table (--python)"),
    (f"uv run --python=/tmp/x/py python {RUN}", "option not in the table (--python)"),
)
CACHES = (  # `--cache-dir` is out of the table (fix pass 1, order change 1), whatever its value
    (f"uv run --cache-dir=.improve/state python {RUN}", "option not in the table (--cache-dir)"),
    ("uv run --cache-dir=/tmp/test_runner.py python -m unittest", "option not in the table (--cache-dir)"),
    ("uv run --cache-dir=.improve/state/c python -m unittest tests.test_a", "option not in the table (--cache-dir)"),
    # fix pass 1: review H (a glob value, a value under `--directory`), review L, structure M
    (f"uv run --cache-dir .improve/stat? python {RUN}", "option not in the table (--cache-dir)"),
    (f"uv run --directory .improve --cache-dir state python {RUN}", "option not in the table (--cache-dir)"),
    (f"uv run --cache-dir .improve python {RUN}", "option not in the table (--cache-dir)"),
    (f"uv run --cache-dir tests python {RUN}", "option not in the table (--cache-dir)"),
)
FIVE = (  # fix pass 1 (order change 1): the five options out of the table, passing at the parent, refused now
    (f"uv run --project /tmp/p python {RUN}", "option not in the table (--project)"),
    (f"uv run --project=/tmp/p python {RUN}", "option not in the table (--project)"),
    (f"uv run --with x python {RUN}", "option not in the table (--with)"),
    (f"uv run --with=x python {RUN}", "option not in the table (--with)"),
    (f"uv run --cache-dir /tmp/y python {RUN}", "option not in the table (--cache-dir)"),
    (f"uv run --index /tmp/i python {RUN}", "option not in the table (--index)"),
    (f"uv run --index=/tmp/i python {RUN}", "option not in the table (--index)"),
    (f"uv run --no-project --reinstall-package x python {RUN}", "option not in the table (--reinstall-package)"),
    (f"uv run --reinstall-package=x python {RUN}", "option not in the table (--reinstall-package)"),
    ("uv run --index=/tmp/i/test_runner.py python3 tests/test_a.py", "option not in the table (--index)"),
)
JSON_TOOL = (  # fix pass 1 (order change 2): `-m json.tool` with an output file operand is refused
    ("python3 -m json.tool in.json .improve/state/x.json", "known program in a form not on the list (python3)"),
    ("timeout 5 python3 -m json.tool in.json x-verdict.md", "known program in a form not on the list (python3)"),
    ("python3 -m json.tool scripts/records.py /tmp/o.json", "known program in a form not on the list (python3)"),
    ("python3 -I -m json.tool scripts/records.py /tmp/o.json", "known program in a form not on the list (python3)"),
    ("python3 -m json.tool --sort-keys scripts/records.py out.json",
     "known program in a form not on the list (python3)"),
    ("python3 -m json.tool --bogus scripts/records.py", "known program in a form not on the list (python3)"),
    ("python3 -m json.tool -- scripts/records.py out.json", "known program in a form not on the list (python3)"),
    ("python3 -m json.tool in.json", None),
    ("python3 -m json.tool scripts/records.py", None),
    ("cat scripts/records.py | python3 -m json.tool", None),
    ("python3 -m json.tool --indent 2 --sort-keys scripts/records.py", None),
    ("python3 -m json.tool --indent=2 -- scripts/records.py", None),
    ("timeout 5 python3 -m json.tool scripts/records.py", None),
    # fix pass 2 (judge H3): each form json_tool_read reads, with two file operands (refused) and with one (passing)
    ("python3 -m json.tool --indent=2 in.json .improve/state/out.json",
     "known program in a form not on the list (python3)"),
    ("python3 -m json.tool --indent 2 in.json .improve/state/out.json",
     "known program in a form not on the list (python3)"),
    ("python3 -m json.tool --indent=2 scripts/records.py", None),
    ("python3 -m json.tool --indent 2 scripts/records.py", None),
) + tuple(
    row for flag in ("--tab", "--compact", "--sort-keys", "--no-ensure-ascii", "--json-lines", "--no-indent", "-h",
                     "--help", "-", "--")
    for row in ((f"python3 -m json.tool {flag} scripts/records.py .improve/state/out.json",
                 "known program in a form not on the list (python3)"),
                (f"python3 -m json.tool {flag} scripts/records.py", None) if flag != "-" else
                ("python3 -m json.tool - scripts/records.py", "known program in a form not on the list (python3)"))
)
SURE = (  # fix pass 1 (order change 4): the option word only when the reading is sure; order hookfalse: the shared
    # reading takes the quotes off, so `<input` is the script and `-O` an option
    ("python3 '<input' --private-note scripts/records.py", None),
    (f"python3 '<input' --private-note {V}", "known program in a form not on the list (python3)"),
    ('python3 "-B" -O scripts/test_runner.py --root .', "option not in the table (-O)"),
    (f"python3 -O {RUN}", "option not in the table (-O)"),
)
QUOTED = (  # fix pass 1 (order change 5): quoted text read as an interpreter call with a `$` word; order hookfalse: only
    # printed it passes, saved beside a command that is no reader it is refused
    ("printf '%s\\n' 'python3 -W ignore $example'", None),
    (f"printf '%s\\n' '{W}' > /tmp/a.sh; sh /tmp/a.sh", "segment not on the list (printf)"),
    ("printf '%s\\n' 'python3 $example' > /tmp/a.sh; sh /tmp/a.sh", "segment not on the list (printf)"),
)
OUTSIDE = (  # an option outside the table with an engine name in the command
    (f"python3 -O {RUN}", "option not in the table (-O)"),
    (f"python3 -E {RUN}", "option not in the table (-E)"),
    (f"python3 -Xdev {RUN}", "option not in the table (-X)"),
    (f"python3 -Bsecret {RUN}", "option not in the table (-s)"),
    (f"uv run --offline python {RUN}", "option not in the table (--offline)"),
    (f"uv run --no-sync python {RUN}", "option not in the table (--no-sync)"),
    (f"uv run -- python {RUN}", "option not in the table"),
    (f"devenv-py -O {RUN}", "option not in the table (-O)"),
    # the word grammar of the new kind: a long option up to `=`, three different words at most, none outside it
    (f"python3 -O {RUN}; python3 -E {RUN}; python3 -X {RUN}; python3 -s {RUN}", "option not in the table (-O, -E, -X)"),
    (f"uv run --env-file=x python {RUN}", "option not in the table (--env-file)"),
    (f"uv run --{'a' * 31} python {RUN}", f"option not in the table (--{'a' * 31})"),
    (f"uv run --{'a' * 32} python {RUN}", "option not in the table"),
    (f"uv run --=x python {RUN}", "option not in the table"),
)
WIDENED = (  # refused at the parent, passing now
    (f"uv run -p 3.13 python {RUN}", None),
    (f"uv run --directory /tmp/w -p 3.13 python {RUN}", None),
    (f"uv run --frozen --python 3.12 python {RUN}", None),
    ("uv run -p 3.12 --no-project python -m unittest tests/test_dispatch_check.py", None),
    ("timeout 5 cat scripts/records.py", None),
    ("timeout 1000 cat scripts/records.py", None),  # fix pass 1 (cross review H5): an integer part of four digits
    (f"timeout 500 {R}", None),
    (f"nice timeout 5 {R}", None),
    (f"timeout 2.5 nice -n 10 {R} --only test_docs.py", None),
)
TEXT_ONLY = (  # refused at the parent and now, the text changes
    (f"W={V} timeout 5 python3 /tmp/w.py", "variable assignment"),
    (f"cat scripts/records.py > {V}; timeout 5 ls", "write into a guarded place"),
    (f"timeout 5 cat scripts/records.py > {V}", "write into a guarded place"),
    (f"timeout 500 {R} > $LOG 2>&1", "$ character"),
    (f"PATH=x timeout 5 echo '{W}' > /tmp/a.sh; sh /tmp/a.sh", "variable assignment; echo outside the accepted form"),
    (f"python3 -W ignore {RUN}", "option not in the table (-W)"),
    (f"uv run -p /tmp/x/py python {RUN}", "option not in the table (-p)"),
    (f"python3 -O {RUN}; sed -i x {V}",
     "option not in the table (-O); known program in a form not on the list (sed)"),
)
UNCHANGED = (
    ("uv run --frozen python -m unittest tests/test_runner_x.py", None),
    (f"uv run --frozen python {RUN}", None),
    (f"python -X dev {RUN}", "option not in the table (-X)"),
    (f"uv run --no-project --directory /tmp/w python {RUN}", None),
    (f"uv run --python 3.11 python {RUN}", None),
    (f"uv run -p3.13 python {RUN}", None),
    (f"python3 -u {RUN}", None),
    (f"python3 -IB {RUN}", None),
    (f"python3 -I -B {RUN}", None),
    ("uv run scripts/test_runner.py --root .", None),
    ("uv run --no-project scripts/test_runner.py --root .", None),
    ("uv run --with x scripts/test_runner.py --root .", "option not in the table (--with)"),
    ("uv run --no-project --no-project scripts/test_runner.py", "known program in a form not on the list (uv)"),
    ("python3 -m unittest tests.test_a scripts/records.py", None),
    ("python3 -m py_compile scripts/records.py", None),
    ("python3 -m json.tool scripts/records.py", None),
    ("python3 -mreview_rounds status", None),
    ("python3 scripts/devenv_engine.py dispatch audit", None),
    ("python3 -c 1 scripts/records.py", "known program in a form not on the list (python3)"),
    ("python3 -c 'import sys' scripts/records.py", "known program in a form not on the list (python3)"),
)


READ_ONLY = (  # refused in the tables above until order hookfalse: reads, and a change of the engine's own source
    ("W=x timeout 5 cat scripts/records.py", None),
    ("cat scripts/records.py > scripts/records.py; timeout 5 ls", None),
    ("timeout 5 cat scripts/records.py > scripts/records.py", None),
    ("W=x timeout 5 echo ok scripts/records.py", None),
    ("sed -i x scripts/records.py", None),
)


class TestJudgements(InProject):
    """The memo's lines, each with the decision and the whole refusal text."""

    def check(self, rows):
        wrong = []
        for command, tail in rows:
            got = self.decided(command)
            want = ("allow", None, None) if tail is None else ("deny", 14, tail)
            if got != want:
                wrong.append(f"{command!r}: {got}")
        self.assertEqual([], wrong)

    def test_option_values_read_as_scripts_are_refused(self):
        self.check(TIGHTENED)

    def test_a_version_that_is_no_version_is_refused(self):
        self.check(VERSIONS)

    def test_a_guarded_cache_folder_is_refused(self):
        self.check(CACHES)

    def test_an_option_outside_the_table_is_refused(self):
        self.check(OUTSIDE)

    def test_table_options_and_the_timeout_prefix_pass(self):
        self.check(WIDENED)

    def test_refused_with_a_new_text(self):
        self.check(TEXT_ONLY)

    def test_reads_behind_the_prefix_pass(self):
        self.check(READ_ONLY)

    def test_unchanged(self):
        self.check(UNCHANGED)

    def test_the_five_uv_options_out_of_the_table_are_refused(self):
        self.check(FIVE)

    def test_a_json_tool_output_file_is_refused(self):
        self.check(JSON_TOOL)

    def test_the_option_word_only_when_the_reading_is_sure(self):
        self.check(SURE)

    def test_quoted_text_read_as_an_interpreter_call_is_refused(self):
        self.check(QUOTED)

    def test_the_fixed_text_names_the_accepted_forms(self):
        self.assertIn(PHRASE, hook_read.CLOSED_REASON)
        out, _, _ = hook_read.decide(self.data(f"python3 -O {RUN}"), str(self.root))
        self.assertTrue(out["hookSpecificOutput"]["permissionDecisionReason"].startswith(hook_read.CLOSED_REASON))

    def test_guarded_places_as_option_values(self):
        for command in (f"uv run --cache-dir .improve/state python {RUN}",
                        f"uv run --cache-dir=.improve/state python {RUN}",
                        f"python3 -X pycache_prefix=.improve/state {RUN}",
                        f"python3 -Xpycache_prefix=.improve/state {RUN}"):
            with self.subTest(command=command):
                self.assertTrue(self.closed(command))
                self.assertEqual("deny", self.decided(command)[0])


# commands of tests/test_refusewhy.py's PARENT table (its first segment no `echo`, `cd` or `timeout`) with their
# closed_out value at the parent
PASSING = (
    'cat notes/x-verdict.md; echo ==',
    'find .improve -delete',
    'rm ../state/review-run*',
    'rm .improve/*/other.txt',
    'rm build/{a,b}.o',
    'rm -rf state',
    'find -delete',
    'find .. -delete',
    'find -O2 . -execdir mv {} /tmp \\;',
    'find build -type f -exec rm {} +',
    'git -C . clean -fdx',
    'git clean -fdxn',
    'git clean -fd src',
    'git stash push -ua',
    'git stash list',
    "find . -name 'review-*' | xargs rm",
    "find src -name '*.pyc' | xargs rm",
    'rsync -a src/ build/',
    'python3 -c "open(\'.improve/sta\'+"',
    'touch imp/state/x',
    'rm other.log',
    'git clean -n',
    'cat lnk/x; echo $HOME',
    'wc -l notes/x-verdict.md && echo $HOME',
    'grep -n H .improve/engine/x-verdict.md',
    'cat notes/*-verdict.md; echo $HOME',
    'uv run scripts/test_runner.py --root . --only test_tda.py test_docs.py',
    'uv run --no-project scripts/test_runner.py --root . 2>&1 | cut -c1-80',
    'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role goal --home /tmp/h',
    'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review | cut -c1-80',
    'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --dry-run --role judge --dry-run',
    'grep -n main scripts/dispatch_check.py | cut -c1-80; echo ok',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo exit=$?',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo no',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py 2>&1 | tail -5',
    'python3 scripts/devenv_engine.py dispatch audit',
)
REFUSED = (
    'uniq /tmp/v .improve/engine/x-verdict.md; echo $HOME',
    'rm -rf .improve/state/dispatch-s*',
    'mv .improve/state/dispatch-sea? /tmp/away',
    'uniq /tmp/v top/.improve/engine/x-verdict.md & true',
    'rm .improve/state/[r]eview-rounds.tsv',
    'rm .improve/state/review-{r,x}*',
    'find .improve/state -exec rm {} +',
    'rsync --remove-source-files -a .improve/state/ /tmp/b/',
    'python3 -c "from pathlib import Path; (Path(\'.improve\')/(\'st\'+\'ate\')/\'x\').write_text(\'1\')"',
    'uniq /tmp/v imp/state/dispatch-seal/x.json',
    'python3 -c "open(\'x-verdict.md\',\'w\').write(\'H 0\')"',
    'cat /tmp/v | tee notes/x-verdict.md',
    'tar -C .improve/engine -xf /tmp/a.tar x-verdict.md',
    'cd - && uniq /tmp/v x-verdict.md; echo ==',
    'python3 -c "import os; os.rename(\'.improve\', \'x\')"',
    'uv run --no-project python scripts/records.py add x',
    'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --tree --role --paths P',
    'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --role judge',
    'uv run --index=/tmp/i/test_runner.py --index test_runner.py python3 scripts/records.py add x',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?[a=3]',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo [a-z] > .improve/state/x',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; \x0becho ok',
    'cat scripts/records.py; cd a b && echo ok > .improve/state/x',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $(uniq /tmp/v .improve/state/x)',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo x >> .improve/state/x',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; scripts/records.py add x',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?; cat $HOME/x > .improve/state/x',
    "grep '$x' scripts/records.py > .improve/state/x",
    'cat scripts/records.py &| true',
    'sed -i s/a/b/ .improve/engine/x-verdict.md',
    'records.py add x',
    'grep -n H .improve/engine/x-verdict.md | /tmp/x/cut -c1-80; echo $?',
    'cat scripts/records.py; $X y',
    'W=x find . -delete scripts/records.py',
    'python3 scripts/records.py add x; A=(privateval other)',
    'a1 .improve/state/x; a2 x; a3 x; a4 x',
)
# held by REFUSED until order hookfalse: reads and echoes, judged alike behind the prefixes
READ_NOW = (
    'cat .improve/engine/x-verdict.md; echo $HOME',
    'cat top/.improve/engine/x-verdict.md & true',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo [a-z]',
    'cat scripts/records.py; cd a b && echo ok',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $(cat f)',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo x >> notes/a',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo scripts/records.py add x',
    'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?; cat $HOME/x',
    "grep '$x' scripts/records.py",
    'sed -i s/a/b/ scripts/records.py',
    'grep -n main scripts/dispatch_check.py | /tmp/x/cut -c1-80; echo $?',
    'a1 scripts/records.py; a2 x; a3 x; a4 x',
)
PREFIXES = ("timeout 5 ", "nice timeout 5 ", "timeout 2.5 nice -n 10 ")
NOT_TAKEN = (  # timeout forms that are not taken off: an engine script behind one is refused, with the text
    (f"timeout 5s python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout 1m python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout .5 python3 {RUN}", "unreadable command; segment not on the list"),
    (f"timeout -s KILL 5 python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout -k 1 5 python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout --foreground 5 python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout --preserve-status 5 python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout ５ python3 {RUN}", "unreadable command; segment not on the list"),
    (f"timeout 5 timeout 5 python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"nice timeout 5 nice python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"/usr/bin/timeout 5 python3 {RUN}", "known program in a form not on the list (python3)"),
    ("timeout 5 sh -c 'cat scripts/records.py'", "segment not on the list (sh)"),
    (f"timeout 5 env python3 {RUN}", "known program in a form not on the list (python3)"),
    (f"timeout 5 xargs python3 {RUN}", "known program in a form not on the list (python3)"),
    ("timeout 5 python3 scripts/records.py add x", "known program in a form not on the list (python3)"),
    (f"timeout 5 echo '{W}' > /tmp/a.sh; sh /tmp/a.sh", "echo outside the accepted form"),
)
NOT_TAKEN_READS = (  # held by NOT_TAKEN until order hookfalse: a read passes behind any prefix the reading follows
    "timeout 5s cat scripts/records.py", "timeout 1m cat scripts/records.py", "timeout -s KILL 5 cat scripts/records.py",
    "timeout -k 1 5 cat scripts/records.py", "timeout --foreground 5 cat scripts/records.py",
    "timeout --preserve-status 5 cat scripts/records.py", "timeout 5 timeout 5 cat scripts/records.py",
    "nice timeout 5 nice cat scripts/records.py", "/usr/bin/timeout 5 cat scripts/records.py",
    "timeout 5; cat scripts/records.py", "timeout 5 env cat scripts/records.py", "timeout 5 xargs cat scripts/records.py",
    "timeout 5 echo ok; cat scripts/records.py", "nice timeout 5 echo scripts/records.py",
)


class TestTimeoutPrefix(InProject):
    """D2: `timeout <number> S` is judged as `S` (closed_out); the forms not taken off are refused."""

    def test_the_prefix_keeps_closed_out(self):
        self.assertGreaterEqual(len(PASSING), 30)
        self.assertGreaterEqual(len(REFUSED), 30)
        wrong = []
        for rows, want in ((PASSING + READ_NOW, False), (REFUSED, True)):
            for command in rows:
                for prefix in ("",) + PREFIXES:
                    if self.closed(prefix + command) != want:
                        wrong.append(prefix + command)
        self.assertEqual([], wrong)

    def test_a_group_takes_no_prefix(self):  # order hookfalse: the read of REFUSED's old row passes; a prefix breaks it
        group = "(cd notes && cat x-verdict.md); echo =="
        self.assertFalse(self.closed(group))
        for prefix in PREFIXES:
            with self.subTest(prefix=prefix):
                self.assertTrue(self.closed(prefix + group))

    def test_an_echo_segment_takes_no_prefix(self):
        for prefix in PREFIXES:
            for command in ("echo ok; cat scripts/records.py", "echo done; " + R, "echo $?; " + R):
                with self.subTest(command=prefix + command):
                    self.assertFalse(self.closed(prefix + command))  # order hookfalse: an echo is a reader
            for command in (f"echo ok > {V}; cat scripts/records.py", f"echo '{W}' > /tmp/a.sh; sh /tmp/a.sh; " + R):
                with self.subTest(command=prefix + command):
                    self.assertTrue(self.closed(prefix + command))

    def test_forms_not_taken_off(self):
        wrong = []
        for command, tail in NOT_TAKEN:
            got = self.decided(command)
            if got != ("deny", 14, tail):
                wrong.append(f"{command!r}: {got}")
        self.assertEqual([], wrong)
        self.assertGreaterEqual(len(NOT_TAKEN), 10)
        self.assertEqual([], [command for command in NOT_TAKEN_READS if self.closed(command)])


# order change 7: the removal guards, sed and a `-m` test runner's `--log` are judged as at the parent commit 4e29d21.
# (command, state_wipe, (decision, guard) in a subagent, (decision, guard) in the main session), computed once by
# calling the hook_read.py of `git archive 4e29d21 scripts baseline` in a project made by make_project(); memo
# prefixall-u1 changed the eight `timeout` rows below: a removal behind `timeout 5` or `timeout -s KILL 5s` is judged
# as the same removal without it (state_wipe 4 or 10, refused with guard 4 or 10)
AS_AT_THE_PARENT = (
    ("find .improve -delete", 4, ("deny", 4), ("deny", 4)),
    ("nice find .improve -delete", 4, ("deny", 4), ("deny", 4)),
    ("timeout 5 find .improve -delete", 4, ("deny", 4), ("deny", 4)),
    ("timeout -s KILL 5s find .improve -delete", 4, ("deny", 4), ("deny", 4)),
    ("git clean -fdx", 4, ("deny", 4), ("deny", 4)),
    ("nice git clean -fdx", 4, ("deny", 4), ("deny", 4)),
    ("timeout 5 git clean -fdx", 4, ("deny", 4), ("deny", 4)),
    ("timeout -s KILL 5s git clean -fdx", 4, ("deny", 4), ("deny", 4)),
    ("rm -rf .impro?e", 4, ("deny", 4), ("deny", 4)),
    ("nice rm -rf .impro?e", 4, ("deny", 4), ("deny", 4)),
    ("timeout 5 rm -rf .impro?e", 4, ("deny", 4), ("deny", 4)),
    ("timeout -s KILL 5s rm -rf .impro?e", 4, ("deny", 4), ("deny", 4)),
    ("rm .improve/state/review-run*", 10, ("deny", 10), ("deny", 10)),
    ("nice rm .improve/state/review-run*", 10, ("deny", 10), ("deny", 10)),
    ("timeout 5 rm .improve/state/review-run*", 10, ("deny", 10), ("deny", 10)),
    ("timeout -s KILL 5s rm .improve/state/review-run*", 10, ("deny", 10), ("deny", 10)),
)
# (command, closed_out at the parent commit 4e29d21)
CLOSED_AS_AT_THE_PARENT = (
    ("sed -n w.improve/state/out scripts/records.py", True),  # order hookfalse, main decision 3: `w` with its file joined
    ("sed -n 1,20p workspace/devenv/scripts/records.py", False),
    ("sed -n 1,20p wendy/proj/scripts/test_runner.py", False),
    ("sed -n 1,20p Work/proj/scripts/devenv_engine.py", False),
    ("sed -n 1,40p .improve/engine/optable-review-verdict.md", False),
    ("sed -n 1,20p www/scripts/records.py", False),
    ("sed -n 1,20p .improve/state/review-rounds.tsv", False),
    ("python3 -m scripts.test_runner --log .improve/state/new.log", False),
)


class TestAsAtTheParent(InProject):
    """Order change 7: what this unit no longer changes keeps the parent's judgement."""

    def test_the_removal_guards_with_and_without_a_prefix(self):
        wrong = []
        for command, wipe, sub, main in AS_AT_THE_PARENT:
            got = (hook_read.state_wipe(command, str(self.proj), str(self.root)), self.decided(command)[:2],
                   self.decided(command, subagent=False)[:2])
            if got != (wipe, sub, main):
                wrong.append(f"{command!r}: {got}")
        self.assertEqual([], wrong)

    def test_sed_and_a_module_runner_log(self):
        wrong = [command for command, closed in CLOSED_AS_AT_THE_PARENT if self.closed(command) != closed]
        self.assertEqual([], wrong)


class TestClosedNames(InProject):
    """D1: closed_names reads the script word after the values of -W, -X and --check-hash-based-pycs (OR the old
    rule); a call with no engine name and no built script word stays outside the closed allow list."""

    def names(self, command):
        return hook_read.closed_names(command, str(self.proj), str(self.root))

    def test_a_built_script_word_after_an_option_value(self):
        for command in ('python3 -X dev "$E" add x', 'python3 -W error "$E" add x', 'python3 -BX dev "$E" add x',
                        'python3 --check-hash-based-pycs always "$E" add x', 'python3 -X "$E" review record',
                        'python3 -Xdev "$E" add x', "python3 -X dev `e` add x", "python3 -W x scripts/*.py"):
            with self.subTest(command=command):
                self.assertTrue(self.names(command))

    def test_calls_with_no_engine_name_stay_outside(self):
        for command in ('python3 -m json.tool "$F"', 'python3 -m unittest "$MOD"', 'python3 -c "print($X)"',
                        "python3 --version", "python3 -O tools/x.py", "uv run python -V",
                        'python3 -Bm unittest "$M"', 'python3 - "$X"', 'python3 -Bc "x" "$X"',
                        'python3 -X dev tools/x.py "$X"'):
            with self.subTest(command=command):
                self.assertFalse(self.names(command))


if __name__ == "__main__":
    unittest.main()
