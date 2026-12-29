"""Tests that the guard judges a plain command with an unpaired brace or a long word in time (scripts/hook_read.py,
order slowguard, C-45): expand_braces and quoted_pieces answer as before and no longer read one text from every
position of it.

The answers are the ones of the version before, also checked against a copy of its two functions and two patterns on
random texts. The time tests count processor time; the end-to-end rows run judged() in temporary git repositories, one
with a seal folder and one without, with HOME a temporary folder.
"""
import ast
import contextlib
import importlib.util
import io
import os
import random
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(f"hook_read_{name}", ROOT / "scripts" / "hook_read.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("slowguard")


class ValueTests(unittest.TestCase):
    def test_brace_lists_are_expanded_as_before(self):
        for text, want in (("{a,b,c}x", "ax bx cx"), ("p{a,{b,c}}q", "paq pbq paq pcq"),
                           ("{a,b}{c,d} {e,f}", "ac ad bc bd e f"), ("{a {b,c}", "{a b c"), ("{,x}", " x"),
                           ("{a}{b,c}", "{a}b {a}c")):
            with self.subTest(text=text):
                self.assertEqual(want, hook_read.expand_braces(text))

    def test_the_pieces_of_quoted_words_are_as_before(self):
        for text, want in (("cp a\\ b c", {"a", "b"}), ("cp 'a  b\tc' \"d  e\tf\"", set("abcdef")),
                           ("it's a b", set())):
            with self.subTest(text=text):
                self.assertEqual(want, hook_read.quoted_pieces(text, hook_read.normalized))

    def test_the_next_search_starts_at_the_word_just_expanded(self):
        starts, pattern = [], hook_read.BRACE_LIST

        class Spy:
            def search(self, text, pos=0):
                starts.append(pos)
                return pattern.search(text, pos)
        with mock.patch.object(hook_read, "BRACE_LIST", Spy()):
            self.assertEqual("x a b", hook_read.expand_braces("x {a,b}"))
        self.assertEqual([0, 2], starts)

    def test_the_patterns_for_quoted_words_read_a_whole_text_only(self):
        """Given a start position, the look behind of QUOTED_BLANK reads before it and the answer is not the one of
        before: the two patterns are used by their definitions and by the findall of quoted_pieces alone."""
        names, used, calls = {"QUOTED_BLANK", "QUOTED_ONLY"}, set(), []
        for path in sorted((ROOT / "scripts").glob("*.py")):
            for top in ast.parse(path.read_text(encoding="utf-8")).body:
                where = getattr(top, "name", None) or ast.unparse(getattr(top, "targets", [top])[0])
                if any(getattr(n, "id", getattr(n, "attr", getattr(n, "name", None))) in names for n in ast.walk(top)):
                    used.add((path.name, where))
                if where == "quoted_pieces":
                    calls += [ast.unparse(n) for n in ast.walk(top)
                              if isinstance(n, ast.Call) and ast.unparse(n.func).startswith("words.")]
        self.assertEqual({("hook_read.py", w) for w in names | {"quoted_pieces"}}, used)
        self.assertEqual(["words.findall(command)"], calls)


class TimeTests(unittest.TestCase):
    """Each input is read in under one second of processor time (hundredths of it here; seconds before)."""

    def quick(self, call):
        started = time.process_time()
        call()
        self.assertLess(time.process_time() - started, 1.0)

    def pieces(self, text):
        self.quick(lambda: hook_read.quoted_pieces(text, str))

    def test_an_open_brace_before_many_commas(self):
        self.quick(lambda: hook_read.expand_braces("{" + "," * 32000))

    def test_a_long_word(self):
        self.pieces("a" * 64000)

    def test_a_long_word_beside_a_continued_line(self):
        self.pieces("wc -l \\\n  b.txt " + "a" * 64000)

    def test_a_long_word_of_quotes(self):
        self.pieces("'" * 64000)

    def test_an_open_quote_before_many_blanks(self):
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                self.pieces(quote + " " * 100000)


# the two patterns and the two functions of the version before, to compare with
OLD_BRACE_LIST = re.compile(r"\{([^{}\s]*,[^{}\s]*)\}")
OLD_QUOTED_BLANK = re.compile(r"'[^']*\s[^']*'|\"[^\"]*\s[^\"]*\"|\S*\\\s\S*")


def old_version():
    """A second copy of the module with the two changed functions of before; normalized and wipe_text call them."""
    old = load("slowguard_before")

    def expand_braces(text):
        for _ in range(old.BRACE_ROUNDS):
            m = OLD_BRACE_LIST.search(text)
            if m is None:
                break
            start, end = m.start(), m.end()
            while start and not text[start - 1].isspace():
                start -= 1
            while end < len(text) and not text[end].isspace():
                end += 1
            pre, post = text[start:m.start()], text[m.end():end]
            text = text[:start] + " ".join(pre + alt + post for alt in m.group(1).split(",")) + text[end:]
        return text

    def quoted_pieces(command, spell):
        return frozenset(old.collapse(w) for q in OLD_QUOTED_BLANK.findall(command) for w in spell(q).split())
    old.expand_braces, old.quoted_pieces = expand_braces, quoted_pieces
    return old


PARTS = ["{", "{", "}", "}", ",", ",", " ", " ", "\t", "\\", "\\", "'", "'", '"', '"', "a", "b", "x", "\n", "\u00a0",
         "\\ ", "\\\n", "{a,b}", "{,", ",}", "  "]


def random_texts():
    rng = random.Random(1)
    for _ in range(2500):
        yield "".join(rng.choice(PARTS) for _ in range(rng.randint(0, 60)))
    for _ in range(100):  # more lists than one command expands (BRACE_ROUNDS)
        yield "".join(rng.choice(["{a,b}", "{c,d,e}", "{,x}", "{a}"]) + rng.choice([" ", " ", "x", ",", "\t", "'"])
                      for _ in range(rng.randint(60, 90)))


class SameAnswerTests(unittest.TestCase):
    def test_random_texts_are_read_as_before(self):
        old, left = old_version(), 0
        for text in random_texts():
            expanded = old.expand_braces(text)
            left += OLD_BRACE_LIST.search(expanded) is not None
            got = [hook_read.expand_braces(text), hook_read.normalized(text), hook_read.wipe_text(text),
                   hook_read.quoted_pieces(text, hook_read.normalized),
                   hook_read.quoted_pieces(text, hook_read.wipe_text)]
            want = [expanded, old.normalized(text), old.wipe_text(text), old.quoted_pieces(text, old.normalized),
                    old.quoted_pieces(text, old.wipe_text)]
            self.assertEqual(want, got, repr(text))
        self.assertGreater(left, 0, "no text had more lists than are expanded")


STATE, ROUNDS = ".improve/state/", "review-rounds.tsv"
SEAL = STATE + "dispatch-seal/x.json"
SUB, MAIN = "general-purpose", None
FOUR = (("seal", SUB), ("seal", MAIN), ("bare", SUB), ("bare", MAIN))


def saved(body, then="cd $T; wc $T/b.txt"):
    return "T=/tmp/x.y\ncat > $T/b.txt <<'EOF'\n" + body + "\nEOF\n" + then + "\n"


def open_brace(lists):
    """One line of plain code: a `{` with no pair, then JSON pieces with no blank between them."""
    return 'for v in ["{broken",' + ",".join(["'{\"blocks\":1,\"at\":%f,\"pct\":85}'%now"] * lists) + "]:"


OPEN3 = "\n".join([open_brace(8)] * 3)
JSON = '{"rows":[' + ",".join('"a%d"' % k for k in range(900)) + '],"at":{"a":1}}'
WORD = "blob = '" + "QUJDREVG" * 1150 + "'"
REMOVE = "rm " + STATE + ROUNDS
PASSING = {"P1 open brace, 24 lists": saved(open_brace(24)), "P3 compact JSON": saved(JSON),
           "P4 one word of 9,200": saved(WORD)}
REFUSED = {
    "R1": saved(OPEN3, REMOVE),
    "R2": saved(JSON, REMOVE),
    "R3": saved(WORD, REMOVE),
    "R4": "rm " + STATE + "{x,review-rounds}.tsv",
    "R5": "rm " + STATE + "{x,{review-rounds,y}}.tsv",
    "R6": "ls {a,b}/{c,d}; rm " + STATE + "{x,review-rounds}.tsv",
    "R7": "rm .improve/{state,x}/{y,review-rounds}.tsv",
    "R8": "rm {,z" + STATE + "x " + STATE + "{x,review-rounds}.tsv",
    "R9": "cat > /tmp/a.sh <<'EOF'\n" + REMOVE + "\nEOF\nsh /tmp/a.sh",
}


class CallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.top = top = Path(tmp.name).resolve()

        def put(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}\n", encoding="utf-8")
        for name in ("seal", "bare"):
            subprocess.run(["git", "init", "-q", str(top / name)], check=True, capture_output=True)
            put(top / name / STATE / ROUNDS)
        put(top / "seal" / SEAL)
        (top / "home").mkdir()
        home = str(top / "home")
        cls.hook = load("slowguard_calls")
        cls.hook.WALL_LIMIT = 600.0  # a busy computer must not refuse here; the processor limit stays as it is
        patch = mock.patch.dict(os.environ, HOME=home, USERPROFILE=home)
        patch.start()
        cls.addClassCleanup(patch.stop)

    def answer(self, command, place, kind):
        """None when the call passes, else the number of the guard that refused it."""
        data = {"tool_name": "Bash", "cwd": str(self.top / place), "session_id": "s",
                "tool_input": {"command": command}}
        if kind:
            data.update(agent_id="a1", agent_type=kind)
        with contextlib.redirect_stderr(io.StringIO()):
            out, counters, _ = self.hook.judged(data, None)
        return None if out is None else counters["guard"]

    def test_a_plain_command_is_judged_within_the_limit(self):
        for name, command in PASSING.items():
            for place in ("seal", "bare"):
                with self.subTest(name, place=place):
                    self.assertIsNone(self.answer(command, place, SUB))

    def test_a_removal_of_the_ledger_is_refused_as_before(self):
        for name, command in REFUSED.items():
            with self.subTest(name):
                self.assertEqual([10] * 4, [self.answer(command, *at) for at in FOUR])


if __name__ == "__main__":
    unittest.main()
