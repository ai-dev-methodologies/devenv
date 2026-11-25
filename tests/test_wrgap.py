"""Tests for the shared reading of a shell command in scripts/hook_read.py: shell_commands, shell_word,
redirect_form and command_position.

The reader is called directly on text; nothing here runs the hook, and only the shell check (K22) runs bash and zsh,
on `printf` lines that print words in an empty folder. Inputs are the rows of the order's
expected-reading table, labelled by their row (X1 ...): `<S>`, `<claude>` and `<tr>` become paths under a temporary
folder, `<J>` a backslash and a line break, `<NL>` a line break; `P` stays the plain word `P`. `home` is a temporary
folder too, so the real home is never named.
"""
import fnmatch
import importlib.util
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_wrgap_under_test", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
# the pieces the shell check (K22) joins into words, as the baseline measurement wrote them
FRAGMENTS = ["a", "bc", "1", "-", "_", ".", "/", "+", ":", "@", "%", ",", "=", "==", "~", "~/", "~x", "x=", "y=", "a=",
             ":=", ":~", "!", "#", "^", "é", "한", "{", "}", "{a,b}", "{}", "[", "]", "*", "?", "''", '""',
             "'q r'", '"s t"', '"$HOME"', "$HOME", "${HOME}", "\\ ", "\\=", "\\~", "\\\\", '"\\$"', '"\\""', "$", "$$",
             "$1", "$x", '"="', '"~"', "'~'", "'='", "\\*", "\\[", "'['", '"["', "$'a'", '"a$"', "${HOME}x", "\"$HOME\"/x"]


class ReaderCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.home = str(base / "home")
        self.root = str(base / "root")
        self.tr = self.root + "/projects/x/a.jsonl"

    def text(self, raw):
        for mark, value in (("<S>", self.root + "/state"), ("<claude>", self.root), ("<tr>", self.tr),
                            ("<J>", "\\\n"), ("<NL>", "\n"), ("<NBSP>", "\u00a0"), ("<TAB>", "\t"), ("<CR>", "\r"),
                            ("<D>", "$"), ("<T>", "~"), ("<BS>", "\\"), ("<BQ>", "`")):
            raw = raw.replace(mark, value)
        return raw

    def read(self, raw):
        return hook_read.shell_commands(self.text(raw), home=self.home)

    def exact(self, raw):
        """A reading that must be known: no reason for the whole text, none in a command but `rewired`."""
        got = self.read(raw)
        self.assertIsNone(got["unknown"], raw)
        for c in got["commands"]:
            self.assertEqual([u for u in c["unknown"] if u != "rewired"], [], (raw, c["span"]))
        return got

    def unknown_or(self, got, check):
        """An unknown reading passes; a known one must pass `check`."""
        if got["unknown"] or any(u != "rewired" for c in got["commands"] for u in c["unknown"]):
            return
        check(got)

    def flagged(self, got, reason):
        """`reason` is the reason for the whole text or is among the reasons of one of its commands."""
        self.assertTrue(got["unknown"] == reason or any(reason in c["unknown"] for c in got["commands"]),
                        (reason, got["unknown"], [c["unknown"] for c in got["commands"]]))

    def bounded(self, call, limit, alarm_after=3.0):
        """Returns `call()`. A call still running after `alarm_after` (three) seconds fails (an alarm, where the
        platform has one), and so does a call that takes `limit` seconds or more."""
        class Stuck(BaseException):
            pass

        def ring(signum, frame):
            raise Stuck()
        alarm = hasattr(signal, "setitimer")
        if alarm:
            old = signal.signal(signal.SIGALRM, ring)
            signal.setitimer(signal.ITIMER_REAL, alarm_after)
        start = time.perf_counter()
        try:
            got = call()
        except Stuck:
            self.fail("the reader did not end within three seconds")
        finally:
            if alarm:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old)
        self.assertLess(time.perf_counter() - start, limit)
        return got

    def fastest(self, text):
        """The shortest of three timed readings of `text`, each held by a 30 second alarm so that a ratio, not a time
        limit, decides the comparison it feeds."""
        spent = []
        for _ in range(3):
            start = time.perf_counter()
            self.bounded(lambda: hook_read.shell_commands(text, home=self.home), 30.0, alarm_after=30.0)
            spent.append(time.perf_counter() - start)
        return min(spent)

    def shells(self, words, home=None, locale=None, make=True):
        """What bash 3.2 and zsh print for each word through `printf '<%s>'`, run in an empty folder with HOME set to
        `home` (`self.home` when not given; an empty text sets an empty HOME and False sets none; the folder is made
        only for a text that is not empty when `make` is true), PATH, `LC_ALL` when `locale` is given and `LCX` (one
        letter outside ASCII, for the locale check): one list of outputs per shell. A shell file that is missing fails
        the test (the check needs both shells); each shell's version text goes to `self.versions`. A batch a syntax
        error stops is run again one word at a time; a word that prints nothing is `<error>`."""
        home = self.home if home is None else home
        empty = str(Path(self.home).parent / "empty")
        if home and make:
            os.makedirs(home, exist_ok=True)
        os.makedirs(empty, exist_ok=True)
        script = str(Path(self.home).parent / "words.sh")
        env = dict({"PATH": "/usr/bin:/bin", "LCX": "é"}, **({"LC_ALL": locale} if locale else {}),
                   **({} if home is False else {"HOME": home}))

        def run(argv, batch):
            with open(script, "w", encoding="utf-8") as fh:
                for k, w in enumerate(batch):
                    fh.write("printf 'W%d:' %d; printf '<%%s>' %s; printf '\\n'\n" % (k, k, w))
            done = subprocess.run(argv + [script], cwd=empty, env=env, capture_output=True, timeout=60)
            got = {}
            for line in done.stdout.decode("utf-8", "replace").split("\n"):
                m = re.match(r"W(\d+):(.*)", line)
                if m:
                    got[int(m.group(1))] = m.group(2)
            return [got.get(k) for k in range(len(batch))]
        outputs, self.versions = {}, getattr(self, "versions", {})
        for name, argv in (("bash", ["/bin/bash", "--noprofile", "--norc"]), ("zsh", ["/bin/zsh", "-f"])):
            if not os.path.exists(argv[0]):
                self.fail("the shell check needs both shells: %s is missing" % argv[0])
            self.versions[name] = run(argv, ['"$BASH_VERSION$ZSH_VERSION"'])[0]
            outputs[name] = []
            for s in range(0, len(words), 200):
                got = run(argv, words[s:s + 200])
                if None in got:
                    got = [(run(argv, [w])[0] or "<error>") for w in words[s:s + 200]]
                outputs[name].extend(got)
        return outputs

    def values(self, words):
        return [w["value"] for w in words]

    def line(self, got, k):
        """The command word and argument values of command k."""
        c = got["commands"][k]
        return [c["command"]["value"] if c["command"] else None] + self.values(c["args"])

    def named(self, got, name):
        return [c for c in got["commands"] if c["command"] and c["command"]["value"] == name]

    def targets(self, c):
        return [(r["kind"], r["target"]["value"] if r["target"] else None) for r in c["redirects"]]

    def shape(self, got):
        """Sibling spans run in order without overlap; an inner command sits inside the command around it."""
        cs = got["commands"]
        for k, c in enumerate(cs):
            if c["parent"] is not None and c["kind"] in ("substitution", "backtick", "procsub", "subshell", "group"):
                outer = cs[c["parent"]]
                self.assertLess(c["parent"], k)
                self.assertTrue(outer["span"][0] <= c["span"][0] and c["span"][1] <= outer["span"][1], (outer, c))
        tops = [c["span"] for c in cs if c["parent"] is None]
        for a, b in zip(tops, tops[1:]):
            self.assertLessEqual(a[1], b[0])


class SharedReadingTests(ReaderCase):
    def test_words_follow_the_shell(self):
        h = self.home
        for raw, k, want in (("git log --out<J>put=x.json", 0, ["git", "log", None]),  # fix pass 4: a joined word is
                             ("git --no-pager log --out<J>put=sealed-repos/x.json", 0,  # one word, its value unknown
                              ["git", "--no-pager", "log", None]),
                             ("git log -<J>-output=x.json", 0, ["git", "log", None]),
                             ("git grep --no-index -<J>Orm -e key", 0, ["git", "grep", "--no-index", None, "-e", "key"]),
                             ("cd <S>/sealed-repos && find . -del<J>ete", 1, ["find", ".", None]),
                             ("cd ~/.c*/st*/se* && find . -del<J>ete", 1, ["find", ".", None]),
                             ("find . -name x -fpr<J>int y", 0, ["find", ".", "-name", "x", None, "y"])):
            with self.subTest("X15", raw=raw):
                got = self.exact(raw)
                self.assertEqual(self.line(got, k), want)
                text = self.text(raw)
                for c in got["commands"]:
                    for w in c["words"]:
                        self.assertEqual(text[w["span"][0]:w["span"][1]], w["raw"])
                self.assertEqual(len([w for w in got["commands"][k]["words"] if "\\\n" in w["raw"]]), 1)
        with self.subTest("X15", raw="cd ~/.c*/st*/se*"):
            arg = self.exact("cd ~/.c*/st*/se* && find . -del<J>ete")["commands"][0]["args"][0]
            self.assertEqual((arg["value"], arg["marks"], arg["pattern"]), (None, ["glob"], "*"))
        with self.subTest("X15", raw="echo x >\\<NL>P"):
            got = self.exact("echo x >\\<NL>P")
            self.assertEqual((len(got["commands"]), self.targets(got["commands"][0])), (1, [("write", "P")]))
        with self.subTest("X15", raw="rm $\\<NL>(echo P)"):
            got = self.exact("rm $\\<NL>(echo P)")
            arg = got["commands"][0]["args"][0]
            self.assertEqual((arg["value"], arg["marks"], self.line(got, 1)),
                             (None, ["substitution", "shell-differs"], ["echo", "P"]))
        for raw in ("echo a &\\<NL>& echo b", "echo a |\\<NL>| echo b", "echo x >\\<NL>>P", "echo x >\\<NL>&2",
                    "echo x 2\\<NL>>P", "echo x &\\<NL>>f"):
            with self.subTest("X65", raw=raw):
                self.flagged(self.read(raw), "shell-differs")
        for raw, value in (("echo a<CR><NL>echo b", None), ("echo a\\<CR><NL>echo b", "a\r")):  # fix pass 4: a bare
            with self.subTest("X60", raw=raw):  # CR is unknown, one after a backslash is a character
                got = self.exact(raw)
                self.assertEqual([self.line(got, 0), self.line(got, 1)], [["echo", value], ["echo", "b"]])
        for raw, want in (("echo a #b", ["echo", "a"]), ("echo a#b", ["echo", None]),
                          ("echo 'a #b' \"a #b\" a\\ #b", ["echo", "a #b", "a #b", None])):  # fix pass 4: `#` unquoted
            with self.subTest("X52", raw=raw):
                got = self.exact(raw)
                self.assertEqual((len(got["commands"]), self.line(got, 0)), (1, want))
        with self.subTest("X52", raw="echo $(echo c # )<NL>)"):
            self.unknown_or(self.read("echo $(echo c # )<NL>)"),
                            lambda got: self.assertEqual(self.line(got, 1), ["echo", "c"]))
        with self.subTest("X67", raw="echo $(printf x)#; rm P"):
            got = self.exact("echo $(printf x)#; rm P")
            c = got["commands"]
            self.assertEqual((len(c), c[0]["args"][0]["raw"], c[0]["args"][0]["value"], c[0]["sep"]),
                             (3, "$(printf x)#", None, ";"))
            self.assertEqual((self.line(got, 1), c[1]["kind"], self.line(got, 2)), (["printf", "x"], "substitution",
                                                                                     ["rm", "P"]))
        with self.subTest("X67", raw="echo a # c \\<NL>rm P"):
            got = self.exact("echo a # c \\<NL>rm P")
            self.assertEqual([self.line(got, k) for k in range(len(got["commands"]))], [["echo", "a"], ["rm", "P"]])
        with self.subTest("X67", raw="echo `printf x`#y"):
            got = self.exact("echo `printf x`#y")
            self.assertEqual(got["commands"][0]["args"][0]["raw"], "`printf x`#y")
            self.assertEqual((self.line(got, 1), got["commands"][1]["kind"]), (["printf", "x"], "backtick"))
        with self.subTest("X67", raw="(echo a)#b<NL>rm P"):
            got = self.exact("(echo a)#b<NL>rm P")
            self.assertEqual([(self.line(got, k), c["kind"]) for k, c in enumerate(got["commands"])],
                             [(["echo", "a"], "subshell"), (["rm", "P"], "top")])
        with self.subTest("X16"):
            raw = "echo '{;}'; git -C /tmp/x status; git clean -fdx; echo 'a;{x,y}'"
            got = self.exact(raw)
            self.assertEqual([raw[c["span"][0]:c["span"][1]] for c in got["commands"]],
                             ["echo '{;}'", "git -C /tmp/x status", "git clean -fdx", "echo 'a;{x,y}'"])
            self.assertEqual([self.line(got, k) for k in range(4)], [["echo", "{;}"], ["git", "-C", "/tmp/x", "status"],
                                                                     ["git", "clean", "-fdx"], ["echo", "a;{x,y}"]])
            self.assertEqual(got["commands"][3]["args"][0]["marks"], [])
        with self.subTest("X17"):
            got = self.exact("echo '{;}'; git -C /tmp/x log; git stash -a; echo 'a;{x,y}'")
            self.assertEqual((len(got["commands"]), self.line(got, 2)), (4, ["git", "stash", "-a"]))
            got = self.exact("git -c 'x=a;b' clean -fdx")
            self.assertEqual((len(got["commands"]), self.line(got, 0)), (1, ["git", "-c", "x=a;b", "clean", "-fdx"]))
            got = self.exact("echo 'a;b'; echo \"c|d\"")
            self.assertEqual([self.line(got, k) for k in range(len(got["commands"]))], [["echo", "a;b"], ["echo", "c|d"]])
        with self.subTest("X49"):
            got = self.exact('echo "a"{b,c} {a,"b"} {01..03} {a,b {} {a} a{,}b y=a{b,c}')
            args = got["commands"][0]["args"]
            self.assertEqual(self.values(args), [None, None, None, None, "{}", "{a}", None, None])  # fix pass 4: not
            self.assertEqual([a["marks"] for a in args[:4]], [["brace"], ["brace"], ["brace"], ["shell-differs"]])
            got = self.exact("x=a{b,c} echo z")  # expanded, a `{` with no `}` is unknown
            self.assertEqual((self.values(got["commands"][0]["assigns"]), self.line(got, 0)), ([None], ["echo", "z"]))
        for raw, want in (('git -c color.ui="x log" clean -fdx', ["git", "-c", "color.ui=x log", "clean", "-fdx"]),
                          ('git -c core.x="a b" stash -a', ["git", "-c", "core.x=a b", "stash", "-a"])):
            with self.subTest("X13", raw=raw):
                got = self.exact(raw)
                self.assertEqual((len(got["commands"]), self.line(got, 0)), (1, want))
        with self.subTest("X14"):
            got = self.exact('git -C ". log" clean -fdx')
            self.assertEqual(self.line(got, 0), ["git", "-C", ". log", "clean", "-fdx"])
            self.assertEqual(got["commands"][0]["args"][0]["lower"], "-c")
            got = self.exact('git -C "<claude>" -c core.x="a log" clean -fdx')
            self.assertEqual(self.line(got, 0), ["git", "-C", self.root, "-c", "core.x=a log", "clean", "-fdx"])
        for raw, assigns, wrappers, want in (
                ('X="a b" rm -rf <claude>/projects', ["X=a b"], [], ["rm", "-rf", self.root + "/projects"]),
                ('env "X=a b" chmod -R 755 <claude>/state', ["X=a b"], ["env"], ["chmod", "-R", "755", self.root + "/state"]),
                ("X=\"a b\" Y='c d' rm P", ["X=a b", "Y=c d"], [], ["rm", "P"]),
                ('X="a b" git clean -fdx', ["X=a b"], [], ["git", "clean", "-fdx"]),
                ('"X=a b" rm P', [], [], ["X=a b", "rm", "P"])):
            with self.subTest("X19", raw=raw):
                got = self.exact(raw)
                c = got["commands"][0]
                self.assertEqual((len(got["commands"]), self.values(c["assigns"]), self.values(c["wrappers"]),
                                  self.line(got, 0)), (1, assigns, wrappers, want))
        with self.subTest("X48"):
            self.assertEqual(self.line(self.exact("a\"b\"'c' r\\m '' \"\" x''y"), 0), ["abc", "rm", "", "", "xy"])
        with self.subTest("X38"):
            arg = self.exact("git -C x clean -fdx")["commands"][0]["args"][0]
            other = self.exact("git -c x clean")["commands"][0]["args"][0]
            self.assertEqual((arg["value"], arg["lower"], other["value"]), ("-C", "-c", "-c"))
        with self.subTest("X39"):
            got = self.exact("echo $HOME/x ~/y \"$HOME/z\" '$HOME' ${HOME}/w ~root $HOMEx ~+ $X ${X} \"${HOME}\"")
            args = got["commands"][0]["args"]
            self.assertEqual(self.values(args), [h + "/x", h + "/y", h + "/z", "$HOME", h + "/w", None, None, None, None,
                                                 None, h])
            self.assertEqual([a["marks"] for a in args[5:10]], [["tilde"], ["variable"], ["tilde"], ["variable"],
                                                                ["variable"]])
        with self.subTest("X44"):
            arg = self.named(self.exact("HOME=/x; rm ~/y"), "rm")[0]["args"][0]
            self.assertEqual((arg["value"], arg["marks"]), (None, ["tilde"]))
            args = self.named(self.exact("export HOME=/x; echo $HOME ~"), "echo")[0]["args"]
            self.assertEqual((self.values(args), [a["marks"] for a in args]), ([None, None], [["variable"], ["tilde"]]))
        with self.subTest("X61"):
            self.assertEqual(self.exact("dd of=~/x")["commands"][0]["args"][0]["marks"], ["tilde"])
            args = self.exact("echo a=~/b a=x:~/c --opt=~/d")["commands"][0]["args"]
            self.assertEqual([a["marks"] for a in args], [["tilde"], ["tilde"], []])
            self.assertEqual(args[2]["value"], "--opt=~/d")
        for raw, k, pattern, value, marks in (("rm -rf ~/x*/\"s\"*", 1, "*", None, ["glob"]),  # fix pass 4: a glob
                                              ("ls \"*\"x '?' \\[a", 0, "[*]x", "*x", []),  # word's pattern is `*`
                                              ("ls \"*\"x '?' \\[a", 1, "[?]", "?", []),
                                              ("ls \"*\"x '?' \\[a", 2, "[[]a", "[a", []),
                                              ("cat $X/a*", 0, "*", None, ["glob", "variable"]),
                                              ("cd ~/.c*/st*/se*", 0, "*", None, ["glob"]),
                                              ("echo plain", 0, "plain", "plain", [])):
            with self.subTest("X66", raw=raw, k=k):
                arg = self.exact(raw)["commands"][0]["args"][k]
                self.assertEqual((arg["pattern"], arg["pattern_lower"], arg["value"], sorted(arg["marks"])),
                                 (pattern, pattern.lower(), value, marks))
        for raw, want, marks in (("echo {a,b}c", [None], [["brace"]]), ("echo {1..3}", [None], [["brace"]]),
                                 ("echo \"{a,b}\" '{a,b}'", ["{a,b}", "{a,b}"], [[], []]),  # fix pass 4: a list
                                 ("echo {a,'b c'}", [None], [["brace"]]),  # is one word, not expanded
                                 ("echo a{b,c}d{e,f}", [None], [["brace"]]),
                                 ("echo \\{a,b\\}", ["{a,b}"], [[]])):
            with self.subTest("X41", raw=raw):
                args = self.exact(raw)["commands"][0]["args"]
                self.assertEqual((self.values(args), [a["marks"] for a in args]), (want, marks))
        with self.subTest("X42"):
            args = self.exact("ls *.txt a?b [ab]c")["commands"][0]["args"]
            self.assertEqual((self.values(args), [a["marks"] for a in args]), ([None] * 3, [["glob"]] * 3))
            args = self.exact("ls \"*\" '*' \\*")["commands"][0]["args"]
            self.assertEqual((self.values(args), [a["marks"] for a in args]), (["*"] * 3, [[]] * 3))
            self.assertEqual(self.exact("[ -f x ]")["commands"][0]["command"]["value"], "[")
        with self.subTest("X40"):
            self.assertEqual(self.line(self.exact("rm $'\\057tmp\\x2fx'"), 0), ["rm", None])  # fix pass 4: `$'...'`
            self.assertEqual(self.line(self.exact("echo $'a\\tb\\nc'"), 0), ["echo", None])  # is not filled in
            for raw in ("echo $'\\q'", 'echo $"a b"'):
                arg = self.read(raw)["commands"][0]["args"][0]
                self.assertEqual((arg["value"], "shell-differs" in arg["marks"]), (None, True))
        for raw, want in (("echo a<NBSP>b", ["echo", None]), ("rm<NBSP>P", [None]),  # fix pass 4: words split as
                          ("echo a<TAB>b", ["echo", "a", "b"]), ("echo a<CR>b", ["echo", None])):  # before, unknown
            with self.subTest("X43", raw=raw):
                got = self.exact(raw)
                self.assertEqual((len(got["commands"]), self.line(got, 0)), (1, want))
        with self.subTest("X55"):
            echo = self.named(self.read("x='a[$(touch m1)]'; echo $((x))"), "echo")[0]
            self.assertEqual((echo["args"][0]["value"], echo["args"][0]["marks"], "arith" in echo["unknown"]),
                             (None, ["variable"], True))
            for raw in ("((x))", "let y", "[[ x -eq 1 ]]"):
                self.flagged(self.read(raw), "arith")
        with self.subTest("X54"):
            got = self.exact("echo \\$\\(x\\) '$(x)' \"\\$(x)\"")
            self.assertEqual((len(got["commands"]), self.line(got, 0)), (1, ["echo", "$(x)", "$(x)", "$(x)"]))
        for raw in ("rm -rf <D><J>HOME/x", "rm -rf <T><J>/x"):  # fix pass 1, item 1: a word read with its lines joined
            with self.subTest("Y1", raw=raw):
                got = self.read(raw)
                self.flagged(got, "shell-differs")
                self.assertIn(got["commands"][0]["args"][1]["value"], (None, h + "/x"))
        for raw in ("H<J>OME=/tmp; rm <T>/x", "HO<J>ME=/tmp/e; rm <T>/x"):
            with self.subTest("Y1", raw=raw):
                got = self.read(raw)
                self.flagged(got, "shell-differs")
                arg = self.named(got, "rm")[0]["args"][0]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        for raw in ("read HOME; rm <T>/x", "HOME[1]=x; rm <T>/x", "for HOME in a; do rm <T>/x; done",
                    "echo <D>{HOME::=x}; rm <T>/x", "printf -v HOME x; rm <T>/x"):  # item 5: any way HOME may change
            with self.subTest("Y5", raw=raw):
                arg = self.named(self.read(raw), "rm")[0]["args"][0]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        with self.subTest("Y5", raw="echo <D>HOME <D>{HOME}; rm <T>/x"):
            arg = self.named(self.read("echo <D>HOME <D>{HOME}; rm <T>/x"), "rm")[0]["args"][0]
            self.assertEqual(arg["value"], h + "/x")
        for raw in ('rm -rf ~"/x"', "rm -rf ~<BS>/x", "rm -rf ~''/x", "rm -rf ~<D>'/'x"):  # item 8: zsh fills these in
            with self.subTest("Y8", raw=raw):
                arg = self.read(raw)["commands"][0]["args"][1]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        for raw in ("ls /bin/ec[^x]o", "ls /bin/ech[[:alpha:]]", "ls /bin/ec[[.h.]]o", "ls /bin/ec[[=h=]]o"):  # item 11
            with self.subTest("Y11", raw=raw):
                pattern = self.read(raw)["commands"][0]["args"][0]["pattern"]
                self.assertTrue(fnmatch.fnmatchcase("/bin/echo", pattern), pattern)
        for raw in ("ls /bin/ec[!x]o", "ls /bin/ec[a-h]o"):
            with self.subTest("Y11", raw=raw):  # fix pass 4: a glob word's pattern is `*`
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["pattern"], "*")
        for raw, k in (('rm -rf ""~/x', 1), ("rm -rf ''~/x", 1), ('echo a=""~/b', 0)):  # fix pass 2, item 2
            with self.subTest("Z2", raw=raw):
                arg = self.read(raw)["commands"][0]["args"][k]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        with self.subTest("Z2", raw='echo "a"~/b'):
            self.assertEqual(self.exact('echo "a"~/b')["commands"][0]["args"][0]["value"], "a~/b")
        for raw in ('ls /bin/ec[^"x"]o', "ls /bin/ec[^<BS>x]o", "ls /bin/ec[^'x']o", 'ls /bin/ech[[:alpha:]"z"]',
                    "ls /bin/ec[^<D>x]o"):  # item 3: a bracket fnmatch may read apart from the shells is `*`
            with self.subTest("Z3", raw=raw):
                pattern = self.read(raw)["commands"][0]["args"][0]["pattern"]
                self.assertTrue(fnmatch.fnmatchcase("/bin/echo", pattern), pattern)
        for raw, want in (('ls /bin/ec[^"x"]o', "*"), ("ls /bin/ec[^x]o", "*")):  # fix pass 4: `*` for a glob word
            with self.subTest("Z3", raw=raw):
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["pattern"], want)
        for raw in ("ls /bin/ec[!x]o", "ls /bin/ec[a-h]o", "ls /tmp/f[0-9]*"):
            with self.subTest("Z3", raw=raw):
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["pattern"], "*")
        for raw in ("echo <D>((HOME=5)); rm <T>/x", 'eval "x=1; HOME=/t"; rm <T>/x',
                    "read x; echo <D>(( <D>x=5 )); rm <T>/x", 'eval "<D>s"; rm <T>/x',
                    "declare -i n; n=HOME=5; rm <T>/x", "read H<J>OME; rm <T>/x"):  # item 6: HOME set anywhere
            with self.subTest("Z6", raw=raw):
                arg = self.named(self.read(raw), "rm")[0]["args"][0]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        with self.subTest("Z6", raw="echo <D>HOME; rm <T>/x"):
            self.assertEqual(self.named(self.read("echo <D>HOME; rm <T>/x"), "rm")[0]["args"][0]["value"], h + "/x")
        with self.subTest("Z9", raw="rm <D>{H<J>OME}/x"):  # item 9: a joined line inside `${...}`
            got = self.read("rm <D>{H<J>OME}/x")
            self.flagged(got, "shell-differs")
            self.assertIn(got["commands"][0]["args"][0]["value"], (None, h + "/x"))
        for word, pattern in (("/bin/e[<D>(echo c])ho", "*"), ("/bin/e[<D>{x:-]}c]ho", "*"),  # fix pass 4: `*`
                              ("/bin/e[<BQ>echo c]<BQ>ho", "*"), ("/bin/e[<D>x]ho", "*"),
                              ('/bin/e["<D>x"]ho', "*"), ("/bin/e[<D>((1))]ho", "*"),
                              ("/bin/e[<BQ>echo c<BQ>h]o", "*")):  # fix pass 3, item 1: a region in a bracket
            with self.subTest("K10", word=word):
                arg = self.read("ls " + word)["commands"][0]["args"][0]
                self.assertEqual((arg["value"], "glob" in arg["marks"], "shell-differs" in arg["marks"]), (None, True, True))
                self.assertEqual((arg["pattern"], fnmatch.fnmatchcase("/bin/echo", arg["pattern"])), (pattern, True))
        for raw, want in (("ls /bin/ec[!x]o", "*"), ("ls /bin/ec[a-h]o", "*"),  # fix pass 4: a glob word is `*`
                          ("ls /tmp/f[0-9]*", "*"), ('ls "<D>x"/[ab]', "*"),
                          ("ls /bin/ec[^'x']o", "*"), ("ls /bin/ec[^<BS>x]o", "*")):  # S38: no region
            with self.subTest("K10", raw=raw):
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["pattern"], want)
        for word in ("<D>e<T>/x", "<D>{e}<T>/x", "<D>(true)<T>/x", '"<D>e"<T>/x', "<BQ><BQ><T>/x", "<D>e<D>f<T>/x",
                     '""<D>e<T>/x'):  # item 2: a region that may be empty before `~`
            with self.subTest("K11", word=word):  # fix pass 4: unknown by the region's own mark, pattern `*`
                arg = self.read("rm -rf " + word)["commands"][0]["args"][1]
                self.assertEqual((arg["value"], arg["marks"] != [], arg["pattern"]), (None, True, "*"))
        with self.subTest("K11", raw="echo x=<D>e<T>/y"):
            arg = self.read("echo x=<D>e<T>/y")["commands"][0]["args"][0]
            self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        for raw, value in (('echo "a"~/b', "a~/b"), ("echo <T>/x", h + "/x")):
            with self.subTest("K11", raw=raw):
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["value"], value)
        with self.subTest("K11", raw="echo a<D>e<T>/x"):
            self.assertNotIn("tilde", self.read("echo a<D>e<T>/x")["commands"][0]["args"][0]["marks"])
        for word in ("~:x", "~=x", "~@x", "~%", "~,x"):  # item 3: only `~` and `~/` are known
            with self.subTest("K12", word=word):
                arg = self.read("zz " + word)["commands"][0]["args"][0]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        with self.subTest("K12", word="~:x pattern"):
            self.assertTrue(fnmatch.fnmatchcase(h + ":x", self.read("zz ~:x")["commands"][0]["args"][0]["pattern"]))
        for raw, value in (("zz ~", h), ("zz ~/x", h + "/x"), ("zz a~:x", "a~:x"), ("echo --opt=~/d", "--opt=~/d")):
            with self.subTest("K12", raw=raw):
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["value"], value)
        for word, pattern in (("/p/{a,{b}}/q", "*"), ("{{a},b}", "*"), ("{a,b{}}", "*"), ("a{b,{c}}", "*"),
                              ("{a,{b},c}", "*"), ("x{{a},}", "*"), ("{a,{b,c}}", "*"), ("{1..{3}}", "*"),
                              ('{a,{"b"}}', "*"), ("{a,{<D>x}}", "*"), ("{a,{b}}c", "*")):  # item 4: nested braces
            with self.subTest("K13", word=word):  # fix pass 4: the pattern is `*` and there is no `braces` field
                args = self.read("zz " + word)["commands"][0]["args"]
                self.assertEqual((len(args), args[0]["value"], "brace" in args[0]["marks"], args[0]["pattern"]),
                                 (1, None, True, pattern))
                self.assertNotIn("braces", hook_read.shell_word(self.text(word)))
        with self.subTest("K13", word="/p/{a,{b}}/q paths"):
            pattern = self.read("zz /p/{a,{b}}/q")["commands"][0]["args"][0]["pattern"]
            self.assertTrue(fnmatch.fnmatchcase("/p/a/q", pattern) and fnmatch.fnmatchcase("/p/{b}/q", pattern))
        for raw, want in (("echo {a,b}c", [None]), ("echo a{b,c}d{e,f}", [None]),  # fix pass 4: one word, unknown
                          ("echo a{,}b", [None]), ("echo {a}", ["{a}"]), ("echo {}", ["{}"])):
            with self.subTest("K13", raw=raw):
                self.assertEqual(self.values(self.read(raw)["commands"][0]["args"]), want)
        for raw in ('<BS>eval "<D>s"; rm <T>/x', '"eval" "<D>s"; rm <T>/x', "command . ./f; rm <T>/x",
                    'export "<D>s"; rm <T>/x', "declare <D>s; rm <T>/x", "read <D>n; rm <T>/x",
                    "printf -v <D>n /t; rm <T>/x", "declare <D>'HOME'=/t; rm <T>/x", "export <D>v=/t; rm <T>/x",
                    "builtin . ./f; rm <T>/x", "mapfile <D>n; rm <T>/x", "getopts o <D>n; rm <T>/x",
                    'unset "<D>n"; rm <T>/x', ": <D>{!n:=/t}; rm <T>/x", "read -r n; rm <T>/x", "printf x; rm <T>/x",
                    "n=HOME=5; rm <T>/x", "x=HOME; echo <D>(( <D>x=5 )); rm <T>/x",
                    "echo H<J>OME; rm <T>/x", "echo eval; rm <T>/x"):  # item 5: HOME may change (S12 S43)
            with self.subTest("K14", raw=raw):
                arg = self.named(self.read(raw), "rm")[-1]["args"][0]
                self.assertEqual((arg["value"], "tilde" in arg["marks"]), (None, True))
        for raw in ("cd /tmp; rm <T>/x", "export foo=1; rm <T>/x", "[ -f x ]; rm <T>/x", "echo <D>HOME; rm <T>/x"):
            with self.subTest("K14", raw=raw):
                self.assertEqual(self.named(self.read(raw), "rm")[-1]["args"][0]["value"], h + "/x")
        for word in ("/bin/ec<D>{x}h]o", "/bin/ec[h<D>{x}o", "/bin/ec<D>x]o", "/bin/ec<BQ>echo h<BQ>]o",
                     "/bin/ec<D>(echo [)h]o", "/bin/ec[h<D>(echo x)o"):  # item 6: a value may bring `[` or `]`
            with self.subTest("K15", word=word):  # fix pass 4: unknown with its marks, pattern `*`
                arg = self.read("ls " + word)["commands"][0]["args"][-1]
                self.assertEqual((fnmatch.fnmatchcase("/bin/echo", arg["pattern"]), arg["value"], arg["marks"] != [],
                                  arg["pattern"]), (True, None, True, "*"))
        for raw, want in (('ls "<D>x"/[ab]', "*"), ("cat <D>X/a*", "*")):
            with self.subTest("K15", raw=raw):
                self.assertEqual(self.read(raw)["commands"][0]["args"][0]["pattern"], want)
        word = hook_read.shell_word
        checked = []  # fix pass 4: every word K18 to K22 reads, with its reading, for the contract K23 holds

        def got_of(raw, home=None):
            text, home = self.text(raw), h if home is None else home
            checked.append((text, home, word(text, home)))
            return checked[-1][2]

        def unknown(got, mark=None):
            self.assertEqual((got["value"], got["lower"], got["pattern"], got["pattern_lower"], got["marks"] != []),
                             (None, None, "*", "*", True), got["raw"])
            if mark is not None:
                self.assertIn(mark, got["marks"], got["raw"])
        for atom, exact, pair, mark in (  # item: the allowed atoms alone give a value, one atom more gives none
                ("bare", [(x, x) for x in ("foo/bar-1.txt", "a:b@c%d,e+f_g", "[", "]", "{", "}", "-x", "1.2.3",
                                           "/p/q_r")], "foo#bar", "shell-differs"),
                ("X", [("--opt=1", "--opt=1"), ("a!b", "a!b"), ("a<T>b", "a~b"), ("cost<D>", "cost$"), ("!x", "!x"),
                       ("p<T>q:r", "p~q:r"), ("a<D>/b", "a$/b")], "=a!b", "zsh-equals"),
                ("U", [(x, x) for x in ("보고서.txt", "é", "été",
                                        "xслово", "٣")], "한<NBSP>글",
                 "shell-differs"),
                ("SQ", [("'a b'", "a b"), ("''", ""), ("x'*'y", "x*y"), ("'<D>x'", "$x"), ("a''b", "ab")],
                 "'a'<D>(x)", "substitution"),
                ("DQ", [('"a b"', "a b"), ("\"a'b\"", "a'b"), ('"a<BS>qb"', "a\\qb"), ('"*"', "*"), ('x"y z"', "xy z")],
                 '"a <D>x"', "variable"),
                ("ESC", [("a<BS> b", "a b"), ("<BS>*", "*"), ("<BS><D>x", "$x"), ("<BS>'", "'"), ("a<BS><T>", "a~")],
                 "<BS>a<D>'b'", "shell-differs"),
                ("DQ_ESC", [('"a<BS><D>b"', "a$b"), ('"a<BS>"b"', 'a"b'), ('"<BS><BS>"', "\\"), ('"<BS><BQ>x"', "`x")],
                 '"a<BS><D>b<D>(x)"', "substitution"),
                ("TILDE", [("<T>", h), ("<T>/x", h + "/x"), ("<T>/a/b.c", h + "/a/b.c"), ("<T>/'q r'", h + "/q r")],
                 "<T>/<D>x", "variable"),
                ("HOME", [("<D>HOME/x", h + "/x"), ("<D>{HOME}/x", h + "/x"), ("<D>HOME", h), ("a<D>HOME", "a" + h)],
                 "<D>HOME/<D>{x:-y}", "variable"),
                ("DQ_HOME", [('"<D>HOME/x"', h + "/x"), ('"<D>{HOME}"', h), ('x"<D>HOME"', "x" + h)],
                 '"<D>HOME/<D>{x:-y}"', "variable"),
                ("ASSIGN", [("x=1", "x=1"), ("x+=a", "x+=a"), ('x="a b"', "x=a b"), ("X_1=a:b", "X_1=a:b"),
                            ("x=", "x=")], "x=<T>/y", "tilde"),
                ("BRACE_LIT", [("{a}", "{a}"), ("{}", "{}"), ("x{a}y", "x{a}y"), ("{'q r'}", "{q r}")], "{a}{b,c}",
                 "brace")):
            for raw, value in exact:
                with self.subTest("K18", atom=atom, raw=raw):
                    got = got_of(raw)
                    self.assertEqual((got["value"], got["marks"]), (value, []))
            with self.subTest("K18", atom=atom, pair=pair):
                unknown(got_of(pair), mark)
        for raw, mark in (("<T>/x", "tilde"), ("<T>", "tilde"), ("<D>HOME/x", "variable"), ('"<D>HOME/x"', "variable")):
            with self.subTest("K18", home=False, raw=raw):  # the home rule: HOME is assigned in the text
                unknown(got_of(raw, False), mark)
        h_words = ['e[[:":]"x]o', "e[x']'o", "{,{a}}<T>/x", "{,{,}}<T>/x", '""{,}<T>/x', "''{,}<T>/x", "<D>e{,}<T>/x",
                   "{,{a}}=rm", '""{,}=rm', "x==ls", "x=a:=ls", "/bin/ec[[:'*'h]o", "/bin/ec[[:<BS>*h]o",
                   "/bin/ec[[:'['h]o", "/bin/ec[[.'?'h]o", "[a'['b", "/bin/e[<D>(echo c])ho", "/bin/e[<D>{x:-]}c]ho",
                   "/bin/e[<BQ>echo c]<BQ>ho", "/bin/e[<D>((1))]ho", "<D>e<T>/x", "<D>{e}<T>/x", "<D>(true)<T>/x",
                   '"<D>e"<T>/x', "<T>:x", "{{a},b}", "{a,{b}}", "/bin/e[<D><J>(echo c])ho", "e[[:<D>(echo :]):]x]o",
                   "/bin/e[<D>x]h]o", "<D><J>HOME/x", "<T><J>/x", '<T>"/x"', "<T><BS>/x", "<T>''/x", "<T><D>'/'x",
                   '""<T>/x', "''<T>/x", 'a=""<T>/b', "/bin/ec[^x]o", "/bin/ech[[:alpha:]]", "/bin/ec[[.h.]]o",
                   "/bin/ec[[=h=]]o", '/bin/ec[^"x"]o', "/bin/ec[^<BS>x]o", "/bin/ec[^'x']o", '/bin/ech[[:alpha:]"z"]',
                   "/bin/ec[^<D>x]o", "/bin/ec[!x]o", "/bin/ec[a-h]o", "/tmp/f[0-9]*", "/bin/e[<D>x]ho",
                   '/bin/e["<D>x"]ho', "/bin/e[<BQ>echo c<BQ>h]o", "<BQ><BQ><T>/x", "<D>e<D>f<T>/x", '""<D>e<T>/x',
                   "x=<D>e<T>/y", "<D>{e}=rm", '"<D>e"=rm', "<BQ><BQ>=rm", "<D>(true)=rm", "<D>e=printf", '""=rm',
                   "<T>=x", "<T>@x", "<T>%", "<T>,x", "/p/{a,{b}}/q", "{a,b{}}", "a{b,{c}}", "{a,{b},c}", "x{{a},}",
                   "{a,{b,c}}", "{1..{3}}", '{a,{"b"}}', "{a,{<D>x}}", "{a,{b}}c", "/bin/ec<D>{x}h]o",
                   "/bin/ec[h<D>{x}o", "/bin/ec<D>x]o", "/bin/ec<BQ>echo h<BQ>]o", "/bin/ec<D>(echo [)h]o",
                   "/bin/ec[h<D>(echo x)o", "<D>{H<J>OME}/x", "--out<J>put=x.json", "{a,b}c", "a{b,c}d{e,f}", "a{,}b",
                   "y=a{b,c}", "{a,b", '<T>/x*/"s"*', "<D>X/a*", "<D>'<BS>057tmp<BS>x2fx'", "<D>'a<BS>tb<BS>nc'",
                   "<D>'<BS>q'", '<D>"a b"', "a<NBSP>b", "a<CR>b", "a#b", "a<BS> #b", "#<D>-'=<"]
        h_words += [shape % c for c in " \r\x0b\x0c\x1f\x85　" for shape in ("{a,%sb}", "/p/{a,%sb}/q")]
        h_commands = ["read HOME; rm <T>/x", "HOME[1]=x; rm <T>/x", "for HOME in a; do rm <T>/x; done",
                      "echo <D>{HOME::=x}; rm <T>/x", "printf -v HOME x; rm <T>/x", "echo <D>((HOME=5)); rm <T>/x",
                      'eval "x=1; HOME=/t"; rm <T>/x', "read x; echo <D>(( <D>x=5 )); rm <T>/x", 'eval "<D>s"; rm <T>/x',
                      "declare -i n; n=HOME=5; rm <T>/x", "read H<J>OME; rm <T>/x", '<BS>eval "<D>s"; rm <T>/x',
                      '"eval" "<D>s"; rm <T>/x', "command . ./f; rm <T>/x", 'export "<D>s"; rm <T>/x',
                      "declare <D>s; rm <T>/x", "read <D>n; rm <T>/x", "printf -v <D>n /t; rm <T>/x",
                      "declare <D>'HOME'=/t; rm <T>/x", "export <D>v=/t; rm <T>/x", "builtin . ./f; rm <T>/x",
                      "mapfile <D>n; rm <T>/x", "getopts o <D>n; rm <T>/x", 'unset "<D>n"; rm <T>/x',
                      ": <D>{!n:=/t}; rm <T>/x", "read -r n; rm <T>/x", "printf x; rm <T>/x", "n=HOME=5; rm <T>/x",
                      "x=HOME; echo <D>(( <D>x=5 )); rm <T>/x", "echo H<J>OME; rm <T>/x", "echo eval; rm <T>/x",
                      "HOME=/x; rm <T>/y"]
        for raw in h_words:  # item: every input the round 4 verdicts and fix passes 1 to 3 wanted unknown
            with self.subTest("K19", word=raw):
                unknown(got_of(raw))
        for raw in h_commands:
            with self.subTest("K19", raw=raw):
                unknown(self.named(self.read(raw), "rm")[-1]["args"][0])
        for atom, mark, words in (  # item: each atom outside the list, alone, at the head, inside, at the end
                ("GLOB", "glob", ["a*b", "*x", "x?", "x=a*"]), ("CLASS", "glob", ["[ab]c", "x[0-9]", "y=[ab]"]),
                ("CLASS_ODD", "glob", ["e[[:alpha:]]o", "[!a'b']", "x[", "[[a]"]),
                ("BRACE_LIST", "brace", ["{a,b}c", "x{a,b}", "y={a,b}", '{"a,b"}', "{a<BS>,b}"]),
                ("BRACE_RANGE", "brace", ["{1..3}", "a{x..z}", "{a'.'.c}", '{"1..3"}']),
                ("BRACE_NEST", "brace", ["{a,{b}}", "x{{a}}"]), ("BRACE_TE", "brace", ["{a}=b", "{a}<T>/x", "x={a}"]),
                ("VAR", "variable", ["<D>x", "a<D>1b", "x=<D>@"]), ("DQ_VAR", "variable", ['"<D>x"', 'a"b<D>1"']),
                ("VAR_ODD", "variable", ["<D>x[1]", "<D>x:h", "a<D>y[2]b", "<D>HOME:h", "<D>HOME[1]"]),
                ("VAROP", "variable", ["<D>{x:-y}", "a<D>{#x}"]),
                ("DQ_VAROP", "variable", ['"<D>{x:-y}"', 'x"<D>{x%y}"']),
                ("SUBST", "substitution", ["<D>(x)", "a<BQ>x<BQ>", "x=<D>(y)"]),
                ("DQ_SUBST", "substitution", ['"<D>(x)"', '"a<BQ>x<BQ>"']),
                ("ARITH", "variable", ["<D>((1+2))", "a<D>((3))b"]), ("DQ_ARITH", "variable", ['"<D>((1+2))"']),
                ("PROC", "procsub", ["<(x)", "a<(x)"]), ("TUSER", "tilde", ["<T>root/x", "<T>u"]),
                ("TILDE_ODD", "tilde", ["<T>:x", "<T>+", '<T>"/x"']),
                ("TILDE_MID", "tilde", ["x=<T>/y", "x=a<T>b", "x=a:<T>/b"]),
                ("EQHEAD", "zsh-equals", ["=ls", "==", "=a!b"]), ("EQ_MID", "zsh-equals", ["x==ls", "x=a:=ls"]),
                ("ANSI", "shell-differs", ["<D>'a'", "x<D>'<BS>n'"]), ("LOCALE", "shell-differs", ['<D>"a"', 'x<D>"b c"']),
                ("XG", "shell-differs", ["a#b", "a^b", "x^", "y=a#b", "^a"]),
                ("JOIN", "shell-differs", ["a<J>b", '"a<J>b"', "x=a<J>b"]),
                ("ASSIGN_SUB", "shell-differs", ["x[1]=a", "y[k]+=b"]),
                ("OTHER", "shell-differs", ["a<NBSP>b", "a<CR>b", "a'b", "a{b", "a]b", "a}b", "한\U0001f600",
                                            "a b", "a\u0085b", "a　b", "a\x0bb", "a\x0cb", "a\x1fb", "a(b"])):
            for raw in words:
                with self.subTest("K20", atom=atom, word=raw):
                    unknown(got_of(raw), mark)
                for place, text in (("argument", "zz " + raw), ("command", raw + " zz")):
                    with self.subTest("K20", atom=atom, word=raw, place=place):
                        got = self.read(text)
                        if got["unknown"] is None:  # a text the reader cannot follow is unknown as a whole
                            c = got["commands"][0]
                            unknown(c["args"][0] if place == "argument" else (c["assigns"] or [c["command"]])[0], mark)
        for raw, mark in (('"=== x"', "zsh-equals"), ("'=x'", "zsh-equals"), ("<BS>=x", "zsh-equals"),
                          ('"<T>"/x', "tilde"), ("''<T>/x", "tilde"), ("<BS><T>/x", "tilde"), ('x=a:"<T>"', "tilde"),
                          ('x="=y"', "zsh-equals"), ("x=<T>/y", "tilde"), ("x==ls", "zsh-equals"), ("x=a:<T>/b", "tilde"),
                          ("x=a:=ls", "zsh-equals"), ("x[1]=a", "shell-differs"), ("[[", "glob")):
            with self.subTest("K21", raw=raw):  # item: the first character rule, the value's places, one character
                unknown(got_of(raw), mark)
        for raw in ('"=ls" P', "=ls P"):
            with self.subTest("K21", raw=raw):
                unknown(self.read(raw)["commands"][0]["command"], "zsh-equals")
        for raw, value in (("x=1", "x=1"), ("x=a=b", "x=a=b"), ('x="a b"', "x=a b"), ('"a"<T>/b', "a~/b"),
                           ("--opt=<T>/d", "--opt=~/d"), ("a<T>:x", "a~:x"), ("<T>", h), ("<T>/x", h + "/x"),
                           ("[", "["), ("]", "]"), ("{", "{"), ("}", "}")):
            with self.subTest("K21", raw=raw):
                got = got_of(raw)
                self.assertEqual((got["value"], got["marks"]), (value, []))
        with self.subTest("K22"):  # item: every value given is what bash 3.2 and zsh print for the word
            def made():
                rnd, seen, words = random.Random(20261119), set(), []
                for _ in range(120000):
                    w = "".join(rnd.choice(FRAGMENTS) for _ in range(rnd.randint(1, 4)))
                    if w in seen or w in ("[", "]", "{", "}"):  # as the measurement: zsh takes `}` alone for a group
                        continue
                    seen.add(w)
                    got = word(w, h)
                    checked.append((w, h, got))
                    if got["value"] is not None:
                        words.append((w, got["value"]))
                        if len(words) == 3000:
                            break
                return words, self.shells([w for w, _ in words])
            words, outputs = self.bounded(made, 30.0, alarm_after=60.0)
            self.assertEqual(len(words), 3000)
            for name, got in outputs.items():
                bad = [(w, out) for (w, value), out in zip(words, got) if out != "<%s>" % value]
                if bad:
                    print("shell versions: %s" % self.versions, file=sys.stderr)
                self.assertEqual(bad, [], (name, self.versions.get(name)))
        e, han = "é", "한"  # fix pass 5: name characters outside ASCII, written as escapes
        for raw in ("<D>" + e, "<D>" + han, "<D>ß", "<D>٣", "<D>²", "<D>ǅ", '"<D>' + e + '"',
                    "cost<D>" + han, "a<D>" + e + "b", "x=<D>" + e, "{<D>" + e + "}", "<D>HOME" + e,
                    '"<D>HOME' + han + '"', "x=<D>HOME" + e, "<D>HOMEß/x"):
            with self.subTest("K26", word=raw):  # item 1: a name character outside ASCII ends no name
                unknown(got_of(raw), "variable")
        with self.subTest("K26", raw='echo x > "<D>HOME/P"<D>' + han):
            r = self.read('echo x > "<D>HOME/P"<D>' + han)["commands"][0]["redirects"][0]
            self.assertEqual((r["kind"], r["target_unknown"]), ("write", True))
        for raw, name in ((han + "=1 printf %s zz", "printf"), ("x" + han + "=1 rm P", "rm"), (e + "=1 rm P", "rm"),
                          (han + "+=1 rm P", "rm")):
            with self.subTest("K26", raw=raw):  # an assignment whose name is not a safe one rewires its command
                c = self.read(raw)["commands"][0]
                self.assertEqual(([a["raw"] for a in c["assigns"]], (c["command"] or {}).get("value"),
                                  "rewired" in c["unknown"]), ([raw.split(" ")[0]], name, True))
        with self.subTest("K26", raw="export " + han + "=<T>/x"):
            unknown(self.read("export " + han + "=<T>/x")["commands"][0]["args"][0], "tilde")
        for raw, value in (("<D>:", "$:"), ("<D>/", "$/"), ("<D>%", "$%"), ("<D>.", "$."), ("<D>,", "$,"),
                           ("cost<D>", "cost$"), ("<D>{HOME}" + e, h + e), ("보고서.txt", "보고서.txt"),
                           ("a" + han + "b", "a" + han + "b"), ("<D>HOME/x", h + "/x")):
            with self.subTest("K26", raw=raw):
                got = got_of(raw)
                self.assertEqual((got["value"], got["marks"]), (value, []))
        with self.subTest("K26", raw="x=1 rm P"):
            self.assertEqual(self.read("x=1 rm P")["commands"][0]["command"]["value"], "rm")
        for home in ("/tmp/a b", "/tmp/a*", "/tmp/a?", "/tmp/a[b", "/tmp/a\tb", "/tmp/" + han):
            for raw in ("<D>HOME/x", "<D>{HOME}/x", "x=<D>HOME/y", "a<D>HOME"):
                with self.subTest("K27", home=home, raw=raw):  # item 2: bash splits and globs an unquoted $HOME
                    unknown(got_of(raw, home), "variable")
        for raw, value in (('"<D>HOME/x"', "/tmp/a b/x"), ("<T>/x", "/tmp/a b/x"), ("<T>", "/tmp/a b"),
                           ('x="<D>HOME"', "x=/tmp/a b")):
            with self.subTest("K27", home="/tmp/a b", raw=raw):  # in double quotes or as `~` the home is one word
                got = got_of(raw, "/tmp/a b")
                self.assertEqual((got["value"], got["marks"]), (value, []))
        for raw in ("<D>HOME/x", "<D>{HOME}/x"):
            with self.subTest("K27", home="plain", raw=raw):
                self.assertEqual(got_of(raw)["value"], h + "/x")
        for raw in ('IFS=/; rm <D>HOME/x <T>/y "<D>HOME/z"', 'IFS=/ rm <D>HOME/x <T>/y "<D>HOME/z"',
                    'read IFS; ls <D>HOME <T>/y "<D>HOME/z"', 'export IFS=x; ls <D>HOME/y <T>/y "<D>HOME/z"',
                    'for IFS in a; do rm <D>HOME/x <T>/y "<D>HOME/z"; done',
                    'echo "a IFS=/ b"; rm <D>HOME/x <T>/y "<D>HOME/z"'):
            with self.subTest("K27", raw=raw):  # IFS assigned in the text: the home is not trusted, as for HOME
                c = [c for c in self.read(raw)["commands"] if c["command"] and c["command"]["value"] in ("rm", "ls")]
                self.assertEqual([a["value"] for a in c[-1]["args"]], [None, None, None])
        with self.subTest("K27", raw="echo hi; rm <D>HOME/x"):
            self.assertEqual(self.named(self.read("echo hi; rm <D>HOME/x"), "rm")[0]["args"][0]["value"], h + "/x")
        for env, raw, value in (("/tmp/hh/", "~/x", "/tmp/hh//x"), ("/tmp/hh/", "$HOME/x", "/tmp/hh//x"),
                                ("/tmp/./h", "$HOME", "/tmp/./h")):
            with self.subTest("K28", env=env, raw=raw):  # item 4: the environment's HOME as the shells write it
                with mock.patch.dict(os.environ, {"HOME": env}):
                    self.assertEqual(word(raw)["value"], value)

        def in_env(env, call):
            """`call()` with HOME set to `env` in the environment, or with no HOME when `env` is False."""
            with mock.patch.dict(os.environ):
                if env is False:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = env
                return call()
        for env in ("", False):  # fix pass 6: an empty or unset HOME is not known, never the account's home
            for raw, mark in (("~/x", "tilde"), ("$HOME/x", "variable"), ('"$HOME"x', "variable")):
                with self.subTest("K28", env="no HOME" if env is False else env, raw=raw):
                    checked.append((raw, None, in_env(env, lambda: word(raw))))
                    unknown(checked[-1][2], mark)
        with self.subTest("K28", home="/tmp/hh/"):
            self.assertEqual(word("~/x", "/tmp/hh/")["value"], "/tmp/hh//x")
        with self.subTest("K29"):  # item 3: the shell check in four environments, locale times a home with a blank
            utf8 = [lc for lc in ("en_US.UTF-8", "C.UTF-8")
                    if set(sum(self.shells(['"${#LCX}"'], locale=lc).values(), [])) == {"<1>"}][:1]
            self.assertTrue(utf8, "no UTF-8 locale is on in both shells: %s" % self.versions)
            spaced = str(Path(self.home).parent / "h b")
            pieces = FRAGMENTS + ["$ß", "$٣", "$²", "$HOMEé", "x한=", "é=", "$HOME/",
                                  "${HOME}/", "$HOME" + "é/"]

            def made(home, locale):
                rnd, seen, words = random.Random(20261119), set(), []
                for _ in range(120000):
                    w = "".join(rnd.choice(pieces) for _ in range(rnd.randint(1, 4)))
                    if w in seen or w in ("[", "]", "{", "}"):
                        continue
                    seen.add(w)
                    got = word(w, home)
                    checked.append((w, home, got))
                    if got["value"] is not None:
                        words.append((w, got["value"]))
                        if len(words) == 2000:
                            break
                return (home, locale, words, self.shells([w for w, _ in words], home, locale))
            runs = self.bounded(lambda: [made(home, lc) for home in (h, spaced) for lc in ("C", utf8[0])], 60.0,
                                alarm_after=90.0)
            for home, locale, words, outputs in runs:
                self.assertEqual(len(words), 2000, (home, locale))
                for name, got in outputs.items():
                    bad = [(w, out) for (w, value), out in zip(words, got) if out != "<%s>" % value]
                    if bad:
                        print("shell versions: %s" % self.versions, file=sys.stderr)
                    self.assertEqual(bad[:5], [], (name, locale, home, self.versions.get(name)))
            self.assertEqual([word(w, spaced)["value"] for w in ("$HOME/x", "${HOME}", '"$HOME"/x')],
                             [None, None, spaced + "/x"])
        for home in ("/tmp/a*", "/tmp/a?", "/tmp/a[b"):  # fix pass 5 addendum: bash globs the home a leading `~` gives
            for raw in ("<T>", "<T>/x", "<T>/'x'"):
                with self.subTest("K30", home=home, raw=raw):
                    unknown(got_of(raw, home), "tilde")
        with self.subTest("K30", home="/tmp/a b*", raw="<T>/x"):
            unknown(got_of("<T>/x", "/tmp/a b*"), "tilde")
        with self.subTest("K30", env="/tmp/a*", raw="<T>/x"):
            with mock.patch.dict(os.environ, {"HOME": "/tmp/a*"}):
                checked.append(("~/x", None, word("~/x")))
            self.assertEqual((checked[-1][2]["value"], "tilde" in checked[-1][2]["marks"]), (None, True))
        for home in ("/tmp/plain", "/tmp/a b", "/tmp/a" + chr(9) + "b", "/tmp/" + han):
            for raw, rest in (("<T>", ""), ("<T>/x", "/x"), ("<T>/'x'", "/x")):
                with self.subTest("K30", home=home, raw=raw):  # no glob character: a blank, a tab, a non-ASCII letter
                    got = got_of(raw, home)
                    self.assertEqual((got["value"], got["marks"]), (home + rest, []))
        for home in ("/tmp/a*", "/tmp/a?", "/tmp/a[b"):
            for raw, value in (('"<D>HOME"/x', home + "/x"), ('x="<D>HOME"', "x=" + home)):
                with self.subTest("K30", home=home, raw=raw):  # in double quotes the home is neither split nor globbed
                    got = word(self.text(raw), home)  # not for K23: the home part of its pattern is left to U2
                    self.assertEqual((got["value"], got["marks"]), (value, []))
            with self.subTest("K30", home=home, raw="<D>HOME/x"):
                unknown(got_of("<D>HOME/x", home), "variable")
        with self.subTest("K30", check="shells"):  # homes with a glob character that matches two folders beside them
            base = Path(self.home).parent
            for sibling in ("ab", "ac"):
                os.makedirs(base / sibling, exist_ok=True)
                (base / sibling / "x").write_text("")

            def made_glob(home):
                rnd, seen, words = random.Random(20261119), set(), []
                for _ in range(120000):
                    w = "".join(rnd.choice(pieces) for _ in range(rnd.randint(1, 4)))
                    if w in seen or w in ("[", "]", "{", "}"):
                        continue
                    seen.add(w)
                    got = word(w, home)  # not for K23 either: a `"$HOME"` word here has the home's glob characters
                    if got["value"] is not None:
                        words.append((w, got["value"]))
                        if len(words) == 500:
                            break
                return home, words, self.shells(["~/x"] + [w for w, _ in words], home, utf8[0])
            runs = self.bounded(lambda: [made_glob(str(base / g)) for g in ("a*", "a?", "a[bc]")], 30.0,
                                alarm_after=60.0)
            for home, words, outputs in runs:
                self.assertIn("><", outputs["bash"][0], (home, "the shell did not glob the home"))
                self.assertEqual([got_of(w, home)["value"] for w in ("~", "~/x", "~/'x'")], [None, None, None])
                self.assertEqual(len(words), 500, home)
                for name, got in outputs.items():
                    bad = [(w, out) for (w, value), out in zip(words, got[1:]) if out != "<%s>" % value]
                    if bad:
                        print("shell versions: %s" % self.versions, file=sys.stderr)
                    self.assertEqual(bad[:5], [], (name, home, self.versions.get(name)))
        for env in ("", False):  # fix pass 6, item 1: no home text, so `~` and HOME give no value
            name = "no HOME" if env is False else env
            for raw, mark in (("~", "tilde"), ("~/x", "tilde"), ('~/"x"', "tilde"), ("~/a/b.c", "tilde"),
                              ('"$HOME"x', "variable"), ('"$HOME"/x', "variable"), ('"$HOME"', "variable"),
                              ("$HOME/x", "variable"), ("${HOME}/x", "variable"), ('x="$HOME"y', "variable"),
                              ('a"$HOME"', "variable"), ('"${HOME}"x', "variable"), ("$HOME", "variable"),
                              ("${HOME}", "variable"), ("a$HOME", "variable"), ('"$HOME/x"', "variable")):
                with self.subTest("K31", env=name, raw=raw):
                    checked.append((raw, None, in_env(env, lambda: word(raw))))
                    unknown(checked[-1][2], mark)
            for raw, place in (('rm "$HOME"x', "argument"), ('echo y > "$HOME"x', "target"),
                               ('"$HOME"x -v', "command"), ("cp a ~/x", "argument"), ("ls >> $HOME/x", "target")):
                with self.subTest("K31", env=name, raw=raw):
                    c = in_env(env, lambda: hook_read.shell_commands(raw))["commands"][0]
                    if place == "target":
                        self.assertTrue(c["redirects"][0]["target_unknown"], raw)
                    else:
                        self.assertIsNone(c["command"]["value"] if place == "command" else c["args"][-1]["value"])
            for raw, value in (("foo/bar-1.txt", "foo/bar-1.txt"), ("a<T>b", "a~b"), ("'<D>HOME'", "$HOME"),
                               ('"<BS><D>HOME"', "$HOME"), ("x=1", "x=1"), ("보고서.txt", "보고서.txt"),
                               ("--opt=<T>/d", "--opt=~/d"), ("<BS><D>HOME/x", "$HOME/x"), ("a<D>/b", "a$/b")):
                with self.subTest("K31", env=name, raw=raw):  # no `~` first and no HOME: the value is the text's
                    checked.append((self.text(raw), None, in_env(env, lambda: word(self.text(raw)))))
                    self.assertEqual((checked[-1][2]["value"], checked[-1][2]["marks"]), (value, []))
            for raw, value in (("~/x", "/tmp/hh/x"), ('"$HOME"x', "/tmp/hhx"), ("$HOME/x", "/tmp/hh/x")):
                with self.subTest("K31", env=name, home="/tmp/hh", raw=raw):  # a home text given is used as given
                    got = in_env(env, lambda: got_of(raw, "/tmp/hh"))
                    self.assertEqual((got["value"], got["marks"]), (value, []))
        for env in ("", False, "/tmp/hh"):  # an empty `home` given is not known and does not fall back on HOME
            for raw, mark in (("~/x", "tilde"), ("~", "tilde"), ('"$HOME"x', "variable"), ('"$HOME"', "variable"),
                              ("$HOME/x", "variable")):
                with self.subTest("K31", env="no HOME" if env is False else env, home="", raw=raw):
                    unknown(in_env(env, lambda: got_of(raw, "")), mark)
        # fix pass 6, item 2: the characters a home may hold for a leading `~` to have a value, written out: ASCII
        # letters and digits, `._-/+:@%,`, a blank, a tab, and (by the rule below) letters and digits outside ASCII
        home_ok = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/+:@%,") | {" ", chr(9)}
        bare_ok = home_ok - {" ", chr(9)}

        def in_set(home):
            return all(c in home_ok or (ord(c) > 127 and (c.isalpha() or c.isdigit())) for c in home)
        outside = [chr(1), chr(127), "'", '"', chr(92), "$", "(", ";", "<", "!", "#", "{", "]", chr(2), chr(31),
                   chr(10), chr(13), chr(0xa0), chr(0x2028), chr(0x301), chr(0x1f600), chr(0xd7), ")", "&", "|", ">",
                   "}", "=", "^", "~", "`", chr(11), chr(27), chr(0x3000), chr(0x85)]
        homes = (["/tmp/q" + c + "b" for c in outside] + [c + "/tmp/qb" for c in (chr(1), chr(127), "'")] +
                 ["/tmp/qb" + c for c in (chr(1), chr(127), "'")])
        for home in homes:
            for raw in ("~", "~/x", '~/"x"'):
                with self.subTest("K32", home=home, raw=raw):
                    unknown(got_of(raw, home), "tilde")
                with self.subTest("K32", env=home, raw=raw):
                    checked.append((raw, None, in_env(home, lambda: word(raw))))
                    unknown(checked[-1][2], "tilde")
            for raw, value in (('"$HOME"/x', home + "/x"), ('x="$HOME"', "x=" + home)):
                with self.subTest("K32", home=home, raw=raw):  # in double quotes every character of the home stays
                    got = got_of(raw, home)
                    self.assertEqual((got["value"], got["marks"]), (value, []))
        for home in ("/tmp/plain", "/tmp/a b", "/tmp/a" + chr(9) + "b", "/tmp/" + han, "/tmp/" + e + "1",
                     "/tmp/" + chr(0x663), "/tmp/x" + chr(0xb2), "/tmp/a.b_c-d+e:f@g%h,i", "/tmp/" + chr(0xdc) + "n",
                     "/tmp/a b" + chr(9) + han + "1"):
            self.assertTrue(in_set(home), home)
            for raw, rest in (("~", ""), ("~/x", "/x"), ('~/"x"', "/x")):
                with self.subTest("K32", home=home, raw=raw):  # every character in the set: the value as before
                    got = got_of(raw, home)
                    self.assertEqual((got["value"], got["marks"]), (home + rest, []))
            with self.subTest("K32", env=home, raw="~/x"):
                checked.append(("~/x", None, in_env(home, lambda: word("~/x"))))
                self.assertEqual((checked[-1][2]["value"], checked[-1][2]["marks"]), (home + "/x", []))
        # fix pass 6, item 3: the shell check on the home axis, an empty or unset HOME and a home of each character
        home_pieces = pieces + ["~", "~/", '"$HOME"', "$HOME", "${HOME}", '"$HOME"x', '"${HOME}"/y']

        def homeward(w):  # the test's own simple rule: HOME outside single quotes and after no backslash, or `~` first
            return "HOME" in re.sub(r"'[^']*'|\\.", "", w, flags=re.S) or w[:1] == "~"

        def joined(seed, home, count):
            rnd, seen, words, wrong = random.Random(seed), set(), [], []
            for _ in range(200000):
                w = "".join(rnd.choice(home_pieces) for _ in range(rnd.randint(1, 4)))
                if w in seen or w in ("[", "]", "{", "}"):
                    continue
                seen.add(w)
                checked.append((w, home, word(w, home)))
                got = checked[-1][2]
                if home is None and homeward(w) and got["value"] is not None:
                    wrong.append(w)
                if got["value"] is not None:
                    words.append((w, got["value"]))
                    if len(words) == count:
                        break
            return words, wrong
        with self.subTest("K33", axis="environment"):
            def made_env(env, locale):
                words, wrong = in_env(env, lambda: joined(20261119, None, 2000))
                return env, locale, words, wrong, self.shells([w for w, _ in words], env, locale)
            runs = self.bounded(lambda: [made_env(env, lc) for env in ("", False) for lc in ("C", utf8[0])], 60.0,
                                alarm_after=90.0)
            for env, locale, words, wrong, outputs in runs:
                self.assertEqual((len(words), wrong[:5]), (2000, []), (env, locale))
                for name, got in outputs.items():
                    bad = [(w, out) for (w, value), out in zip(words, got) if out != "<%s>" % value]
                    if bad:
                        print("shell versions: %s" % self.versions, file=sys.stderr)
                    self.assertEqual(bad[:5], [], (name, locale, env, self.versions.get(name)))
        with self.subTest("K33", axis="bytes"):  # a home of each byte but the glob ones, and letters outside ASCII
            chars = [chr(b) for b in range(1, 128) if chr(b) not in "*?["] + [chr(x) for x in (
                0xe9, 0xd55c, 0xa0, 0xb2, 0x663, 0x2028, 0x1f600, 0x301, 0xd7, 0x3000, 0x85)]
            fixed = ["~", "~/x", '~/"x"', '"$HOME"/x', 'x="$HOME"', '"$HOME"', "$HOME/x", "${HOME}", "a$HOME"]
            parent = str(Path(self.home).parent)

            def scan():
                rows = []
                for k, c in enumerate(chars):
                    home = parent + "/q" + c + "b"
                    for w in fixed:
                        checked.append((w, home, word(w, home)))
                    got = {w: g for w, h, g in checked[-len(fixed):]}
                    extra, _ = joined(20261120 + k, home, 20)
                    pairs = [(w, got[w]["value"]) for w in fixed if got[w]["value"] is not None] + extra
                    outs = [] if c == chr(10) else [self.shells([w for w, _ in pairs], home, lc, make=False)
                                                   for lc in ("C", utf8[0])]
                    rows.append((c, home, got, extra, pairs, outs))
                return rows
            for c, home, got, extra, pairs, outs in self.bounded(scan, 60.0, alarm_after=90.0):
                self.assertEqual(len(extra), 20, home)
                for w in fixed[:3]:  # a leading `~`: a value only for a home of the set
                    self.assertEqual(got[w]["value"] is not None, in_set(home), (home, w))
                    if not in_set(home):
                        self.assertIn("tilde", got[w]["marks"], (home, w))
                self.assertEqual([got[w]["value"] for w in fixed[3:6]], [home + "/x", "x=" + home, home], home)
                self.assertEqual([got[w]["value"] is not None for w in fixed[6:]], [set(home) <= bare_ok] * 3, home)
                for lc, outputs in zip(("C", utf8[0]), outs):
                    for name, out in outputs.items():
                        bad = [(w, o) for (w, value), o in zip(pairs, out) if o != "<%s>" % value]
                        if bad:
                            print("shell versions: %s" % self.versions, file=sys.stderr)
                        self.assertEqual(bad[:5], [], (name, lc, home, self.versions.get(name)))
        with self.subTest("K23", words=len(checked)):  # item: the contract on every word read above
            for text, home, got in checked:
                if got["value"] is None:
                    self.assertEqual((got["marks"] != [], got["lower"], got["pattern"], got["pattern_lower"],
                                      "braces" in got or "text" in got), (True, None, "*", "*", False), text)
                else:
                    rest = got["pattern"].replace("[*]", "").replace("[?]", "").replace("[[]", "")
                    self.assertEqual((got["marks"], got["lower"], fnmatch.fnmatchcase(got["value"], got["pattern"]),
                                      "*" in rest or "?" in rest), ([], got["value"].lower(), True, False), text)
        for raw in ("echo <D>'a<BS>tb'", "echo a#b", "echo a^b", "echo a<J>b", "echo a<NBSP>b", "echo a<CR>b",
                    "echo {a,b}c", "ls *.txt"):  # item: the price, words once exact or a pattern are unknown
            with self.subTest("K24", raw=raw):
                unknown(self.read(raw)["commands"][0]["args"][0])
        with self.subTest("K24", word="[a'"):  # a quote with no end: the word's marks say so, not a command reason
            unknown(word("[a'", h), "shell-differs")
        with self.subTest("K24", word="#<D>x[1]'"):  # S35: the pass ends at that quote, once (an arithmetic text once)
            got = word(self.text("#<D>x[1]'"), h)
            self.assertEqual((got["value"], got["arith"]), (None, [("expression", "1")]))
        with self.subTest("K24", row="X15"):
            arg = self.exact("git log --out<J>put=x.json")["commands"][0]["args"][1]
            self.assertEqual((arg["value"], arg["marks"], arg["joined"]), (None, ["shell-differs"], "--output=x.json"))
        with self.subTest("K24", row="X40"):
            unknown(self.read("rm <D>'<BS>057tmp<BS>x2fx'")["commands"][0]["args"][0], "shell-differs")
        with self.subTest("K24", row="X41"):
            args = self.exact("echo {a,b}c")["commands"][0]["args"]
            self.assertEqual((len(args), args[0]["value"], args[0]["marks"]), (1, None, ["brace"]))
        with self.subTest("K24", row="X43"):
            self.assertIsNone(self.exact("rm<NBSP>P")["commands"][0]["command"]["value"])
        with self.subTest("K24", row="X49"):
            unknown(self.read("echo {a,b")["commands"][0]["args"][0], "shell-differs")
        with self.subTest("K24", row="X52"):
            unknown(self.read("echo a<BS> #b")["commands"][0]["args"][0], "shell-differs")
        with self.subTest("K24", row="X60"):
            unknown(self.exact("echo a<CR><NL>echo b")["commands"][0]["args"][0], "shell-differs")
        with self.subTest("K24", row="X66"):
            arg = self.exact('rm -rf <T>/x*/"s"*')["commands"][0]["args"][1]
            self.assertEqual((arg["value"], arg["marks"], arg["pattern"]), (None, ["glob"], "*"))

    def test_inner_commands_are_their_own_commands(self):
        with self.subTest("X4"):
            got = self.exact("cd <S> && git log $(echo --output=x.json)")
            c = got["commands"]
            self.assertEqual((self.line(got, 1), c[1]["args"][1]["marks"]), (["git", "log", None], ["substitution"]))
            self.assertEqual((self.line(got, 2), c[2]["kind"], c[2]["parent"], c[2]["depth"]),
                             (["echo", "--output=x.json"], "substitution", 1, 1))
            self.shape(got)
        with self.subTest("X12"):
            got = self.exact("cd <S> && ls `touch x`")
            c = got["commands"]
            self.assertEqual((self.line(got, 1), self.line(got, 2), c[2]["kind"], c[2]["parent"]),
                             (["ls", None], ["touch", "x"], "backtick", 1))
            self.shape(got)
        for raw, inner in (("rm $(echo <tr>)", [["echo", self.tr]]), ('rm "$(echo <tr>)"', [["echo", self.tr]]),
                           ("rm $(printf %s <tr>)", [["printf", "%s", self.tr]]), ("rm $(ls <tr>*)", [["ls", None]]),
                           ("rm -f $(ls -t <claude>/projects/x/*.jsonl | tail -n +5)",
                            [["ls", "-t", None], ["tail", "-n", "+5"]])):
            with self.subTest("X18", raw=raw):
                got = self.exact(raw)
                text = self.text(raw)
                outer = [a for a in got["commands"][0]["args"] if "substitution" in a["marks"]]
                self.assertEqual(len(outer), 1)
                self.assertEqual((outer[0]["value"], text[outer[0]["span"][0]:outer[0]["span"][1]]), (None, outer[0]["raw"]))
                self.assertEqual([self.line(got, k) for k in range(1, len(got["commands"]))], inner)
                self.assertEqual({(c["kind"], c["parent"]) for c in got["commands"][1:]}, {("substitution", 0)})
                self.shape(got)
        for raw in ("(rm P)", "( rm P )"):
            with self.subTest("X20", raw=raw):
                got = self.exact(raw)
                c = got["commands"]
                self.assertEqual((len(c), self.line(got, 0), c[0]["kind"], c[0]["depth"], c[0]["parent"]),
                                 (1, ["rm", "P"], "subshell", 1, None))
        for raw, want in (("true && (rm P)", [(["true"], "top", "&&"), (["rm", "P"], "subshell", "")]),
                          ("echo a; (rm P)", [(["echo", "a"], "top", ";"), (["rm", "P"], "subshell", "")]),
                          ("{ rm P; }", [(["rm", "P"], "group", ";")]),
                          ("true && { rm P; }", [(["true"], "top", "&&"), (["rm", "P"], "group", ";")])):
            with self.subTest("X20", raw=raw):
                got = self.exact(raw)
                self.assertEqual([(self.line(got, k), c["kind"], c["sep"]) for k, c in enumerate(got["commands"])], want)
                self.assertEqual([c["depth"] for c in got["commands"] if c["kind"] != "top"], [1])
                self.shape(got)
        with self.subTest("X20", raw="(echo x ->P)"):
            got = self.exact("(echo x ->P)")
            self.assertEqual((self.line(got, 0), got["commands"][0]["kind"], self.targets(got["commands"][0])),
                             (["echo", "x", "-"], "subshell", [("write", "P")]))
        with self.subTest("X20", raw="f() { rm P; }; f"):
            got = self.read("f() { rm P; }; f")
            self.assertEqual(self.line(got, 0), ["rm", "P"])
            f = self.named(got, "f")[0]
            self.assertEqual(("rewired" in f["unknown"], f["rewired_by"]), (True, [(0, "function")]))
            got = self.read("function g { rm P; }; g")
            self.assertEqual((self.line(got, 0), self.named(got, "g")[0]["rewired_by"]), (["rm", "P"], [(0, "function")]))
        for raw, kind in (("echo $(echo x ->P)", "substitution"), ("echo `echo x ->P`", "backtick")):
            with self.subTest("X25", raw=raw):
                got = self.exact(raw)
                c = got["commands"]
                self.assertEqual((self.line(got, 1), c[1]["kind"], self.targets(c[1]), self.targets(c[0])),
                                 (["echo", "x", "-"], kind, [("write", "P")], []))
                self.shape(got)
        for raw, inner in (("sh -c 'rm P'", [["rm", "P"]]), ('bash -lc "rm P"', [["rm", "P"]]),
                           ("zsh -c 'rm P'", [["rm", "P"]]), ("eval 'rm P'", [["rm", "P"]]), ("eval rm P", [["rm", "P"]]),
                           ("bash -c 'echo a; rm P'", [["echo", "a"], ["rm", "P"]])):
            with self.subTest("X34", raw=raw):
                got = self.exact(raw)
                kids = [k for k, c in enumerate(got["commands"]) if c["kind"] == "shell-string"]
                self.assertEqual([self.line(got, k) for k in kids], inner)
                self.assertEqual({got["commands"][k]["parent"] for k in kids}, {0})
        with self.subTest("X34", raw='sh -c "$X"'):
            got = self.read('sh -c "$X"')
            self.assertEqual((len(got["commands"]), "shell-fed" in got["commands"][0]["unknown"]), (1, True))
        for raw, kind in (("bash <<'EOF'<NL>rm P<NL>EOF", "heredoc-shell"), ("sh <<< 'rm P'", "heredoc-shell"),
                          ("echo 'rm P' | sh", "fed-shell"), ("sh <<EOF<NL>rm P<NL>EOF", "heredoc-shell")):
            with self.subTest("X35", raw=raw):
                got = self.exact(raw)
                rm = self.named(got, "rm")
                self.assertEqual([(self.line(got, got["commands"].index(c)), c["kind"]) for c in rm], [(["rm", "P"], kind)])
                shell = got["commands"][rm[0]["parent"]]
                self.assertIn(shell["command"]["value"], ("sh", "bash"))
        for raw in ("cat <<'EOF' | sh<NL>rm P<NL>EOF", 'echo "$X" | sh', 'cat <<EOF | sh<NL>echo "\\$(rm P)"<NL>EOF',
                    'sh <<EOF<NL>echo "\\$(rm P)"<NL>EOF', "echo 'echo a\\x3brm P' | sh", "printf 'rm %s\\n' P | sh"):
            with self.subTest("X35", raw=raw):
                got = self.read(raw)
                shell = self.named(got, "sh")
                self.assertEqual((len(shell), "shell-fed" in shell[0]["unknown"], self.named(got, "rm")), (1, True, []))
        for raw in ("echo $(echo $(echo $(echo $(echo deep))))", "sh -c 'sh -c \"sh -c \\\"sh -c deep\\\"\"'"):
            with self.subTest("X36", raw=raw):
                got = self.read(raw)
                self.assertIsNone(got["unknown"])
                self.assertEqual([c["depth"] for c in got["commands"]], [0, 1, 2, 3])
                self.assertIn("depth", got["commands"][3]["unknown"])
                self.assertFalse(any(self.line(got, k) in (["echo", "deep"], ["deep"]) for k in range(len(got["commands"]))))
        with self.subTest("X37"):
            got = self.exact("cat > f <<'EOF'<NL>rm P<NL>EOF")
            r = got["commands"][0]["redirects"]
            self.assertEqual((len(got["commands"]), self.targets(got["commands"][0])[0], r[1]["kind"], r[1]["body_use"]),
                             (1, ("write", "f"), "heredoc", "data"))
            got = self.exact("cat <<'EOF'<NL>$(rm P)<NL>EOF")
            self.assertEqual((len(got["commands"]), got["commands"][0]["redirects"][0]["body_use"]), (1, "data"))
            got = self.exact("cat <<EOF<NL>$(rm P)<NL>EOF")
            self.assertEqual((self.line(got, 1), got["commands"][1]["kind"], got["commands"][1]["parent"]),
                             (["rm", "P"], "substitution", 0))
            for raw in ('echo "rm P"', "echo 'a > b; c'"):
                got = self.exact(raw)
                self.assertEqual((len(got["commands"]), got["commands"][0]["redirects"]), (1, []))
            got = self.exact("python3 - <<'EOF'<NL>rm P<NL>EOF")
            self.assertEqual((len(got["commands"]), got["commands"][0]["redirects"][0]["body_use"]), (1, "other"))
        with self.subTest("X50"):
            got = self.exact('"$(printf "%s" "a b")" "x$(echo "p q")y"')
            c = got["commands"]
            self.assertEqual((c[0]["command"]["raw"], c[0]["command"]["value"], c[0]["command"]["marks"]),
                             ('"$(printf "%s" "a b")"', None, ["substitution"]))
            self.assertEqual((c[0]["args"][0]["raw"], c[0]["args"][0]["value"]), ('"x$(echo "p q")y"', None))
            self.assertEqual([self.line(got, k) for k in (1, 2)], [["printf", "%s", "a b"], ["echo", "p q"]])
            self.shape(got)
        for raw, kind in (("echo ${X:-$(touch m1)}", "substitution"), ("echo ${X:-`touch m2`}", "backtick")):
            with self.subTest("X53", raw=raw):
                got = self.exact(raw)
                self.assertEqual((got["commands"][0]["args"][0]["marks"], got["commands"][1]["kind"]), (["variable"], kind))
                self.assertEqual(self.line(got, 1)[0], "touch")
        for raw, kind in (("sh -s <<'EOF'<NL>rm P<NL>EOF", "heredoc-shell"), ("echo 'rm P' | sh -", "fed-shell"),
                          ("bash /dev/stdin <<< 'rm P'", "heredoc-shell"), ("source /dev/stdin <<< 'rm P'", "heredoc-shell")):
            with self.subTest("X56", raw=raw):
                rm = self.named(self.read(raw), "rm")
                self.assertEqual([(self.values(c["args"]), c["kind"]) for c in rm], [(["P"], kind)])
        with self.subTest("X56", raw=". <(echo 'rm P')"):
            got = self.read(". <(echo 'rm P')")
            self.flagged(got, "shell-differs")
            self.assertEqual([(self.values(c["args"]), c["kind"]) for c in self.named(got, "rm")], [(["P"], "fed-shell")])
        for raw in ('cat <<"EOF"<NL>$(rm P)<NL>EOF', "cat <<\\EOF<NL>$(rm P)<NL>EOF", 'cat <<E"O"F<NL>$(rm P)<NL>EOF'):
            with self.subTest("X59", raw=raw):
                got = self.read(raw)
                if got["unknown"] is None:
                    self.assertEqual((self.named(got, "rm"), got["commands"][0]["redirects"][0]["body_use"]), ([], "data"))
        with self.subTest("X59", raw="cat <<EOF && rm P<NL>x<NL>EOF"):
            got = self.exact("cat <<EOF && rm P<NL>x<NL>EOF")
            self.assertEqual([self.line(got, 0), self.line(got, 1)], [["cat"], ["rm", "P"]])
        with self.subTest("X59", raw="cat <<A <<B<NL>1<NL>A<NL>2<NL>B"):
            got = self.exact("cat <<A <<B<NL>1<NL>A<NL>2<NL>B")
            self.assertEqual((len(got["commands"]), [r["kind"] for r in got["commands"][0]["redirects"]]),
                             (1, ["heredoc", "heredoc"]))
        with self.subTest("X68", raw="trap 'rm P' EXIT"):
            got = self.read("trap 'rm P' EXIT")
            self.assertEqual((self.line(got, 0), self.line(got, 1), got["commands"][1]["kind"], got["commands"][1]["parent"]),
                             (["trap", "rm P", "EXIT"], ["rm", "P"], "shell-string", 0))
        with self.subTest("X68", raw='alias ls="rm"<NL>ls P'):
            got = self.read('alias ls="rm"<NL>ls P')
            c = got["commands"]
            self.assertEqual((self.line(got, 0), self.line(got, 1), c[1]["kind"], self.line(got, 2)),
                             (["alias", "ls=rm"], ["rm"], "shell-string", ["ls", "P"]))
            self.assertEqual(("rewired" in c[2]["unknown"], c[2]["rewired_by"]), (True, [(0, "builtin")]))
        with self.subTest("X68", raw="unset 'a[$(rm P)]'"):
            got = self.read("unset 'a[$(rm P)]'")
            self.assertEqual((len(got["commands"]), "arith" in got["commands"][0]["unknown"]), (1, True))
        with self.subTest("X68", raw='ls() { rm "$@"; }; ls P'):
            got = self.read('ls() { rm "$@"; }; ls P')
            c = got["commands"]
            self.assertEqual((self.line(got, 0), c[0]["args"][0]["marks"], self.line(got, 1)),
                             (["rm", None], ["variable"], ["ls", "P"]))
            self.assertEqual(("rewired" in c[1]["unknown"], c[1]["rewired_by"]), (True, [(0, "function")]))
        for raw, rule in (("PATH=/tmp/x; ls P", "assign"), ("GIT_DIR=/x git status", "assign"), ("jobs -x rm P", "builtin")):
            with self.subTest("X68", raw=raw):
                c = self.read(raw)["commands"][-1]
                self.assertEqual(("rewired" in c["unknown"], c["rewired_by"]), (True, [(0, rule)]))
        for raw in (". ./f<NL>ls P", "source ./f; ls P", "setopt aliases; ls P", "shopt -s expand_aliases; ls P",
                    "emulate sh; ls P", 'ls () { rm "$@"; }; ls P', "for PATH in /x; do ls P; done",
                    ": ${PATH:=/x}; ls P", "export LD_PRELOAD=x.so; ls P", 'command_not_found_handler() { rm "$1"; }; P',
                    "n=path; : ${(P)n::=/x}; ls P"):
            with self.subTest("X68", raw=raw):
                got = self.read(raw)
                last = [c for c in got["commands"] if c["command"] and c["command"]["value"] in ("ls", "P")][-1]
                self.assertIn("rewired", last["unknown"])
                self.assertTrue(last["rewired_by"])
        for raw in ("x=1; ls P", "set -euo pipefail; ls P", "export foo=1; cd /tmp; echo a; ls P"):
            with self.subTest("X68", raw=raw):
                ls = self.named(self.exact(raw), "ls")[0]
                self.assertEqual((ls["unknown"], ls["rewired_by"]), ([], []))
        with self.subTest("X72"):
            got = self.read("[[ a > b ]]")
            self.unknown_or(got, lambda g: self.assertEqual([r for c in g["commands"] for r in c["redirects"]], []))
            got = self.read("case x in a|b) rm P;; esac")
            self.unknown_or(got, lambda g: self.assertEqual(
                ([self.values(c["args"]) for c in self.named(g, "rm")], [c["command"]["value"] for c in g["commands"]
                                                                       if c["command"] and c["command"]["value"] != "rm"]),
                ([["P"]], [])))
            got = self.read("a=(x y)")
            self.unknown_or(got, lambda g: self.assertEqual(
                ([a["raw"] for c in g["commands"] for a in c["assigns"]], [c["kind"] for c in g["commands"]]),
                (["a=(x y)"], ["top"])))
            got = self.read("echo ${X:-a;b}")
            self.unknown_or(got, lambda g: self.assertEqual(
                (len(g["commands"]), g["commands"][0]["args"][0]["raw"], g["commands"][0]["args"][0]["marks"]),
                (1, "${X:-a;b}", ["variable"])))
        with self.subTest("X73"):
            got = self.exact("git commit -m \"$(cat <<'EOF'<NL>fix the reader<NL>EOF<NL>)\"")
            c = got["commands"]
            self.assertEqual((len(c), self.line(got, 0), self.line(got, 1), c[1]["kind"]),
                             (2, ["git", "commit", "-m", None], ["cat"], "substitution"))
            self.assertEqual([(r["kind"], r["body_use"]) for r in c[1]["redirects"]], [("heredoc", "data")])
            got = self.exact('echo "$(git log --format="%H")"')
            self.assertEqual(self.line(got, 1), ["git", "log", "--format=%H"])
            self.shape(got)
        with self.subTest("X46"):
            got = self.exact('echo "$(echo "x")"; rm P')
            self.assertEqual([self.line(got, k) for k in range(3)], [["echo", None], ["echo", "x"], ["rm", "P"]])
            self.shape(got)
            got = self.exact('echo "$(rm P)"')
            self.assertEqual((self.line(got, 1), got["commands"][1]["kind"]), (["rm", "P"], "substitution"))
        for raw in ("echo 'rm P' | bash --norc", "echo 'rm P' | bash --rcfile /dev/null", "bash --norc <<'EOF'<NL>rm P<NL>EOF",
                    "bash --rcfile F -c 'rm P'", "bash --init-file F -c 'rm P'"):  # fix pass 1, item 2: long options
            with self.subTest("Y2", raw=raw):
                got = self.read(raw)
                self.assertIn("shell-fed", self.named(got, "bash")[0]["unknown"])
                self.assertEqual([c for c in got["commands"] if c["command"] and c["command"]["value"] in ("F", "/dev/null")],
                                 [])
        for raw in ("bash -eo pipefail -c 'rm P'", "bash -co pipefail 'rm P'"):  # item 3: `o` ends a cluster, takes a value
            with self.subTest("Y3", raw=raw):
                got = self.exact(raw)
                self.assertEqual([(self.values(c["args"]), c["kind"]) for c in self.named(got, "rm")], [(["P"], "shell-string")])
                self.assertNotIn("shell-fed", self.named(got, "bash")[0]["unknown"])
                self.assertEqual(self.named(got, "pipefail"), [])
        with self.subTest("Y3", raw="bash -oe pipefail -c 'rm P'"):
            self.assertIn("shell-fed", self.named(self.read("bash -oe pipefail -c 'rm P'"), "bash")[0]["unknown"])
        for raw in ("bash <(echo rm P)", "sh <(echo rm P)"):  # item 4: a script read from a process substitution
            with self.subTest("Y4", raw=raw):
                self.assertIn("shell-fed", self.read(raw)["commands"][0]["unknown"])
        with self.subTest("Y17", raw="type ls; rm P"):  # item 17: `type` is not in the safe set
            rm = self.named(self.read("type ls; rm P"), "rm")[0]
            self.assertEqual(("rewired" in rm["unknown"], rm["rewired_by"]), (True, [(0, "builtin")]))
        for raw in ("chpwd_functions=f; rm P", "for chpwd_functions in a; do rm P; done"):  # item 18: zsh hook arrays
            with self.subTest("Y18", raw=raw):
                rm = self.named(self.read(raw), "rm")[0]
                self.assertEqual(("rewired" in rm["unknown"], "assign" in [r for _, r in rm["rewired_by"]]), (True, True))
        with self.subTest("Y18", raw="foo_bar=1; rm P"):
            self.assertNotIn("rewired", self.named(self.read("foo_bar=1; rm P"), "rm")[0]["unknown"])
        for raw, use in (("tee f <<'EOF'<NL>rm P<NL>EOF", "data"), ("cat <<'EOF'<NL>rm P<NL>EOF", "data"),
                         ("python3 - <<'EOF'<NL>rm P<NL>EOF", "other")):  # item 20: data only for `cat` and `tee`
            with self.subTest("Y20", raw=raw):
                redirects = self.read(raw)["commands"][0]["redirects"]
                self.assertEqual([r["body_use"] for r in redirects if r["kind"] == "heredoc"], [use])
        with self.subTest("Z4", raw="heredoc"):  # fix pass 2, item 4: a heredoc body zsh runs as code
            got = self.read("x='<D>(rm P)'<NL>cat <<EOF<NL><D>{(e)x}<NL>EOF<NL>ls P")
            cat, ls = self.named(got, "cat")[0], self.named(got, "ls")[0]
            self.assertEqual(("shell-differs" in cat["unknown"], "rewired" in ls["unknown"],
                              [r["body_use"] for r in cat["redirects"]]), (True, True, ["other"]))  # body_use unchanged
        for raw in ("sh =(echo rm P)", "bash <D>X 'rm P'", "sh <D>{F} 'rm P'", "echo 'rm P' | bash <D>X"):  # item 5
            with self.subTest("Z5", raw=raw):
                shell = [c for c in self.read(raw)["commands"] if c["command"] and c["command"]["value"] in ("sh", "bash")]
                self.assertIn("shell-fed", shell[0]["unknown"])
        with self.subTest("Z5", raw="bash -c 'echo hi'"):
            self.assertNotIn("shell-fed", self.named(self.read("bash -c 'echo hi'"), "bash")[0]["unknown"])

    def test_the_command_word_after_assignments_wrappers_and_keywords(self):
        keywords = {"if", "then", "fi", "!", "while", "do", "done", "for", "x", "case", "esac", "a)", "time"}
        for raw in ("if rm P; then :; fi", "! rm P", "while rm P; do :; done", "for x in a b; do rm P; done",
                    "case x in a) rm P ;; esac", "time rm P"):
            with self.subTest("X29", raw=raw):
                got = self.exact(raw)
                self.assertEqual([self.values(c["args"]) for c in self.named(got, "rm")], [["P"]])
                self.assertFalse({c["command"]["value"] for c in got["commands"] if c["command"]} & keywords)
        for raw, wrappers in (("timeout 5 rm P", ["timeout", "5"]), ("timeout -s KILL 5 rm P", ["timeout", "-s", "KILL", "5"]),
                              ("nice -n 10 rm P", ["nice", "-n", "10"]), ("nice -10 rm P", ["nice", "-10"]),
                              ("env -u X rm P", ["env", "-u", "X"]), ("env -u X -u Y rm P", ["env", "-u", "X", "-u", "Y"]),
                              ("env -i FOO=1 rm P", ["env", "-i"]), ("env -C D rm P", ["env", "-C", "D"]),
                              ("sudo -u U rm P", ["sudo", "-u", "U"]), ("exec -a x rm P", ["exec", "-a", "x"]),
                              ("command -p rm P", ["command", "-p"]), ("nohup rm P", ["nohup"])):
            with self.subTest("X30", raw=raw):
                got = self.exact(raw)
                c = got["commands"][0]
                self.assertEqual((len(got["commands"]), self.values(c["wrappers"]), self.line(got, 0)),
                                 (1, wrappers, ["rm", "P"]))
                if raw.startswith("env -i"):
                    self.assertEqual(self.values(c["assigns"]), ["FOO=1"])
                if raw.startswith("env -C"):
                    self.assertEqual(c["chdir"]["value"], "D")
        with self.subTest("X30", raw="noglob rm P"):
            got = self.read("noglob rm P")
            self.flagged(got, "shell-differs")
            self.assertEqual((self.values(got["commands"][0]["wrappers"]), self.line(got, 0)), (["noglob"], ["rm", "P"]))
        with self.subTest("X30", raw="xargs -I {} rm {}"):
            got = self.exact("xargs -I {} rm {}")
            self.assertEqual((self.values(got["commands"][0]["wrappers"]), self.line(got, 0)),
                             (["xargs", "-I", "{}"], ["rm", "{}"]))
        for raw, want in (("env -S'rm P'", ["rm", "P"]), ("env --split-string='rm P'", ["rm", "P"]),
                          ("env -S 'rm P' x", ["rm", "P", "x"])):
            with self.subTest("X31", raw=raw):
                got = self.exact(raw)
                c = got["commands"][0]
                self.assertEqual((self.line(got, 0), c["wrappers"][0]["value"], len(c["wrappers"]) >= 2), (want, "env", True))
        for raw, value in (("\\rm P", "rm"), ("r''m P", "rm"), ('"rm" P', "rm"), ("/bin/rm P", "/bin/rm")):
            with self.subTest("X32", raw=raw):
                c = self.exact(raw)["commands"][0]
                self.assertEqual((c["command"]["value"], c["command"]["raw"]), (value, raw[:-2]))
        for raw in ("env --unse=X rm P", "nice -x rm P", "sudo -s 'rm P'", "sudo -i rm P", "coproc rm P", "timeout rm P",
                    "$CMD P", "=rm P", "`printf rm` P", "/bin/r? P"):
            with self.subTest("X33", raw=raw):
                got = self.read(raw)
                c = got["commands"][0]
                self.assertTrue(c["unknown"])
                self.assertTrue(c["command"] is None or c["command"]["value"] is None)
                self.assertEqual(self.named(got, "rm"), [])
        with self.subTest("X5"):
            got = self.exact("cd <S> && env -S'GIT_EXTERNAL_DIFF=rm git' diff --no-index a.json b.json")
            c = got["commands"][1]
            self.assertEqual((self.values(c["wrappers"]), self.values(c["assigns"]), self.line(got, 1)),
                             (["env", "-SGIT_EXTERNAL_DIFF=rm git"], ["GIT_EXTERNAL_DIFF=rm"],
                              ["git", "diff", "--no-index", "a.json", "b.json"]))
        with self.subTest("X6"):
            got = self.exact("cd <S> && env -SGIT_PAGER=x git log")
            c = got["commands"][1]
            self.assertEqual((self.values(c["wrappers"]), self.values(c["assigns"]), self.line(got, 1)),
                             (["env", "-SGIT_PAGER=x"], ["GIT_PAGER=x"], ["git", "log"]))
        with self.subTest("X51"):
            self.assertEqual(self.line(self.exact("! true"), 0), ["true"])
            self.assertEqual(self.line(self.exact("echo a !b"), 0), ["echo", "a", "!b"])
        with self.subTest("X58"):
            got = self.read("find . -exec rm P \\;")
            self.assertEqual((self.line(got, 0), "exec-command" in got["commands"][0]["unknown"]),
                             (["find", ".", "-exec", "rm", "P", ";"], True))
            for raw, wrapper in (("xargs sh -c 'rm P' _", "xargs"), ("env sh -c 'rm P'", "env")):
                got = self.exact(raw)
                c = got["commands"]
                self.assertEqual((self.values(c[0]["wrappers"]), self.line(got, 0)[:3], self.line(got, 1), c[1]["kind"]),
                                 ([wrapper], ["sh", "-c", "rm P"], ["rm", "P"], "shell-string"))
        for raw in ("time -p rm P", "repeat 2 rm P", "nocorrect rm P"):
            with self.subTest("X64", raw=raw):
                got = self.read(raw)
                self.flagged(got, "shell-differs")
                self.assertEqual(self.line(got, 0), ["rm", "P"])
        with self.subTest("X64", raw="time rm P"):
            self.assertEqual(self.line(self.exact("time rm P"), 0), ["rm", "P"])
        for raw in ("if [[ -n x ]] rm P", "if (( 1 )) rm P"):
            with self.subTest("X69", raw=raw):
                rm = self.named(self.read(raw), "rm")
                self.assertEqual([(self.values(c["args"]), "shell-differs" in c["unknown"]) for c in rm], [(["P"], True)])
        with self.subTest("X69", raw="for x (a b) rm P"):
            got = self.read("for x (a b) rm P")
            self.assertTrue(got["unknown"] or all("shell-differs" in c["unknown"] for c in self.named(got, "rm")))
        with self.subTest("X69", raw="if [[ -n x ]]; then rm P; fi"):
            rm = self.named(self.exact("if [[ -n x ]]; then rm P; fi"), "rm")
            self.assertEqual([self.values(c["args"]) for c in rm], [["P"]])
        for raw, chdir in (("env -iu X rm P", None), ("env -uX rm P", None), ("nice -n10 rm P", None),
                           ("sudo -Eu U rm P", None), ("timeout -sKILL 5 rm P", None), ("sudo -D D rm P", "D")):
            with self.subTest("X71", raw=raw):
                self.unknown_or(self.read(raw), lambda g: self.assertEqual(
                    (self.line(g, 0), g["commands"][0]["chdir"]["value"] if g["commands"][0]["chdir"] else None),
                    (["rm", "P"], chdir)))
        with self.subTest("X1"):
            got = self.exact("cd <S> && p=-Orm; git grep --no-index $p -e key")
            c = got["commands"]
            self.assertEqual((self.line(got, 0), c[0]["sep"], self.values(c[1]["assigns"]), c[1]["command"], c[1]["sep"]),
                             (["cd", self.root + "/state"], "&&", ["p=-Orm"], None, ";"))
            self.assertEqual((self.line(got, 2), c[2]["args"][2]["marks"]),
                             (["git", "grep", "--no-index", None, "-e", "key"], ["variable"]))
        with self.subTest("X2"):
            got = self.exact("cd <S> && o=--output=x.json; git log $o")
            self.assertEqual((self.values(got["commands"][1]["assigns"]), self.line(got, 2)),
                             (["o=--output=x.json"], ["git", "log", None]))
        with self.subTest("X3"):
            got = self.exact("cd <S> && echo --output=x.json | xargs git log")
            c = got["commands"]
            self.assertEqual((self.line(got, 1), c[1]["sep"], self.values(c[2]["wrappers"]), self.line(got, 2)),
                             (["echo", "--output=x.json"], "|", ["xargs"], ["git", "log"]))
        for raw, assigns in (("X<J>=y rm P", [None]), ("X<J>Y=1 rm P", [None]), ("for x in a; d<J>o rm P; done", None),
                             ("if true; th<J>en rm P; fi", None), ("if false; then :; e<J>lse rm P; fi", None),
                             ("t<J>ime rm P", None), ("no<J>glob rm P", None)):  # fix pass 1, item 1: joined lines
            with self.subTest("Y1", raw=raw):
                got = self.read(raw)
                self.flagged(got, "shell-differs")
                rm = self.named(got, "rm")
                self.assertEqual([self.values(c["args"]) for c in rm], [["P"]])
                if assigns:
                    self.assertEqual(self.values(rm[0]["assigns"]), assigns)
                self.assertFalse({c["command"]["value"] for c in got["commands"] if c["command"]} &
                                 {"do", "then", "else", "time", "noglob"})
        for raw in ("\\time rm P", "'time' rm P", "env time rm P"):  # item 6: the program `time` runs the next words
            with self.subTest("Y6", raw=raw):
                self.flagged(self.read(raw), "exec-command")
        with self.subTest("Y6", raw="time rm P"):
            self.assertNotIn("exec-command", self.read("time rm P")["commands"][0]["unknown"])
        for raw, want in (("{,} rm P", [None, "rm", "P"]), ("{,rm} P", [None, "P"]), ("echo {,}", ["echo", None])):
            with self.subTest("Y9", raw=raw):  # item 9; fix pass 4: the list is one word, unknown, not expanded
                got = self.read(raw)
                self.assertTrue(raw.startswith("echo") or "shell-differs" in got["commands"][0]["unknown"])
                self.assertEqual([w for c in got["commands"] for w in ([c["command"]] if c["command"] else []) + c["args"]
                                  if w["value"] == ""], [])
                self.assertEqual(self.line(got, 0), want)
        for raw in ("{rm P}", "echo a}", "{printf,X}"):  # item 10: braces zsh reads as a group or a word
            with self.subTest("Y10", raw=raw):
                self.flagged(self.read(raw), "shell-differs")
        with self.subTest("Y10", raw="find . -exec rm {} \\;"):
            self.assertNotIn("shell-differs", self.read("find . -exec rm {} \\;")["commands"][0]["unknown"])
        with self.subTest("Y19", raw="( ( ( env -S 'echo hi' ) ) )"):  # item 19: the depth reaches command_position
            self.flagged(self.read("( ( ( env -S 'echo hi' ) ) )"), "env-split")
        with self.subTest("Y19", raw="( ( env -S 'echo hi' ) )"):
            self.assertEqual(self.line(self.exact("( ( env -S 'echo hi' ) )"), 0), ["echo", "hi"])
        for raw in ("<D>{e}=rm P", '"<D>e"=rm P', "<BQ><BQ>=rm P", "<D>(true)=rm P"):  # fix pass 3, item 2
            with self.subTest("K11", raw=raw):  # fix pass 4: unknown by the region's own mark, pattern `*`
                word = self.read(raw)["commands"][0]["command"]
                self.assertEqual((word["value"], word["marks"] != [], fnmatch.fnmatchcase("/bin/rm",
                                                                                          word["pattern"])),
                                 (None, True, True))
        with self.subTest("K11", raw="<D>e=printf X"):
            word = self.read("<D>e=printf X")["commands"][0]["command"]
            self.assertEqual((word["value"], word["marks"] != [], word["pattern"]), (None, True, "*"))
        with self.subTest("K11", raw="a<D>e=rm P"):
            self.assertNotIn("zsh-equals", self.read("a<D>e=rm P")["commands"][0]["command"]["marks"])
        with self.subTest("Z2", raw='""=rm P'):  # fix pass 2, item 2: zsh reads `=rm` once the quotes go
            word = self.read('""=rm P')["commands"][0]["command"]
            self.assertEqual((word["value"], "zsh-equals" in word["marks"]), (None, True))
        with self.subTest("K25", raw="echo {a,b}c"):  # fix pass 4: a brace list is not expanded, one word stays one
            args = self.read("echo {a,b}c")["commands"][0]["args"]
            self.assertEqual((len(args), args[0]["value"], args[0]["marks"], args[0]["pattern"]), (1, None, ["brace"], "*"))
        with self.subTest("K25", raw="x=a{b,c} echo z"):  # an assignment's value is not turned back into its text
            a = self.read("x=a{b,c} echo z")["commands"][0]["assigns"][0]
            self.assertEqual((a["value"], "brace" in a["marks"], "text" in a, "braces" in a), (None, True, False, False))
        with self.subTest("K25", raw="ls *.txt"):
            a = self.read("ls *.txt")["commands"][0]["args"][0]
            self.assertEqual((a["value"], a["marks"], a["pattern"]), (None, ["glob"], "*"))
        with self.subTest("K25", raw="echo x >{a,b}"):
            r = self.read("echo x >{a,b}")["commands"][0]["redirects"][0]
            self.assertEqual((r["kind"], r["target_unknown"], r["target"]["value"]), ("write", True, None))
        with self.subTest("K25", raw="{a,b}c rm P"):
            c = self.read("{a,b}c rm P")["commands"][0]
            self.assertEqual((c["command"]["value"], self.values(c["args"]), "shell-differs" in c["unknown"]),
                             (None, ["rm", "P"], True))
        for raw, want in (("echo {a}", "{a}"), ("echo {}", "{}"), ("echo 'a;{x,y}'", "a;{x,y}")):
            with self.subTest("K25", raw=raw):
                self.assertEqual(self.values(self.exact(raw)["commands"][0]["args"]), [want])

    def test_every_redirection_form_is_classified(self):
        def form(r):
            return (r["kind"], r["fd"], r["both"], r["target"]["value"] if r["target"] else None, r["shell_differs"])
        with self.subTest("X7"):
            got = self.exact("cd <S> && echo ->x")
            self.assertEqual((self.line(got, 1), [form(r) for r in got["commands"][1]["redirects"]]),
                             (["echo", "-"], [("write", None, False, "x", False)]))
        with self.subTest("X8"):
            got = self.exact('cd <S> && echo "gitdir: /tmp/e/.git" 1<>.git')
            self.assertEqual((self.line(got, 1), [form(r) for r in got["commands"][1]["redirects"]]),
                             (["echo", "gitdir: /tmp/e/.git"], [("readwrite", "1", False, ".git", False)]))
        for raw, want, args in (("ls >>&ls", ("append", None, True, "ls", True), ["ls"]),
                                ("echo hi >&|cat", ("write", None, True, "cat", True), ["echo", "hi"])):
            with self.subTest("X9" if "ls" in raw else "X10", raw=raw):
                got = self.read(raw)
                self.assertTrue(got["commands"] and got["commands"][0]["redirects"][0]["shell_differs"])
                self.assertEqual((len(got["commands"]), self.line(got, 0), [form(r) for r in got["commands"][0]["redirects"]]),
                                 (1, args, [want]))
        with self.subTest("X11"):
            self.assertEqual([form(r) for r in self.exact("ls <>f")["commands"][0]["redirects"]],
                             [("readwrite", None, False, "f", False)])
        for raw in ("echo x ->P", "echo x -> P"):
            with self.subTest("X21", raw=raw):
                got = self.exact(raw)
                self.assertEqual((self.line(got, 0), self.targets(got["commands"][0])), (["echo", "x", "-"], [("write", "P")]))
        for raw, fd in (("echo x 1<>P", "1"), ("ls <>P", None)):
            with self.subTest("X22", raw=raw):
                self.assertEqual([form(r) for r in self.exact(raw)["commands"][0]["redirects"]],
                                 [("readwrite", fd, False, "P", False)])
        for raw, kind, differs in (("echo x >>& P", "append", True), ("echo x >&| P", "write", True),
                                   ("echo x &>> P", "append", True), ("echo x &>| P", "write", True),
                                   ("echo x &> P", "write", False)):
            with self.subTest("X23", raw=raw):
                got = self.read(raw)
                self.assertEqual((len(got["commands"]), self.line(got, 0), [form(r) for r in got["commands"][0]["redirects"]]),
                                 (1, ["echo", "x"], [(kind, None, True, "P", differs)]))
        for raw, want in (("echo x >&P", ("write", None, True, "P", False)), ("echo x >& P", ("write", None, True, "P", False)),
                          ("echo x >!P", ("write", None, False, "P", True)), ("echo x >! P", ("write", None, False, "P", True)),
                          ("echo x >>! P", ("append", None, False, "P", True)),
                          ("echo x {v}>P", ("write", "{v}", False, "P", True)),
                          ("echo x 2>P", ("write", "2", False, "P", False)), ("echo x 9>P", ("write", "9", False, "P", False))):
            with self.subTest("X24", raw=raw):
                got = self.read(raw)
                self.assertEqual((self.line(got, 0), [form(r) for r in got["commands"][0]["redirects"]]),
                                 (["echo", "x"], [want]))
        for raw, kind in (("echo x >$(echo P)", "substitution"), ("echo x >`echo P`", "backtick"),
                          ('echo x > "$(echo P)"', "substitution")):
            with self.subTest("X26", raw=raw):
                got = self.exact(raw)
                r = got["commands"][0]["redirects"]
                self.assertEqual([(x["kind"], x["target_unknown"], x["target"]["marks"]) for x in r],
                                 [("write", True, ["substitution"])])
                self.assertEqual((self.line(got, 1), got["commands"][1]["kind"]), (["echo", "P"], kind))
        for raw in ("echo x ><NL>P", "echo x > ; rm P", "echo x >"):
            with self.subTest("X27", raw=raw):
                got = self.read(raw)
                r = got["commands"][0]["redirects"]
                self.assertEqual([(x["kind"], x["target"], x["target_unknown"]) for x in r], [("write", None, True)])
        for raw, want in (("cat P 2>&1", [("dup", "2", False, "1", False)]), ("cat P >&2", [("dup", None, False, "2", False)]),
                          ("cat P >&-", [("close", None, False, "-", False)]),
                          ("cat P 2>&-", [("close", "2", False, "-", False)]),
                          ("cat P 2>/dev/null", [("write", "2", False, "/dev/null", False)]),
                          ("cat <P", [("read", None, False, "P", False)]),
                          ("echo x > a > b", [("write", None, False, "a", False), ("write", None, False, "b", False)]),
                          ("> P", [("write", None, False, "P", False)]),
                          ("echo x2>P", [("write", None, False, "P", False)])):
            with self.subTest("X28", raw=raw):
                got = self.exact(raw)
                self.assertEqual((len(got["commands"]), [form(r) for r in got["commands"][0]["redirects"]]), (1, want))
        with self.subTest("X28", raw="echo x2>P"):
            self.assertEqual(self.line(self.exact("echo x2>P"), 0), ["echo", "x2"])
        with self.subTest("X28", raw="cat P 3>&1-"):
            got = self.read("cat P 3>&1-")
            self.assertEqual([form(r) for r in got["commands"][0]["redirects"]], [("write", "3", True, "1-", True)])
        with self.subTest("X28", raw="diff <(cat P) /tmp/x"):
            got = self.exact("diff <(cat P) /tmp/x")
            c = got["commands"]
            self.assertEqual((c[0]["args"][0]["marks"], self.values(c[0]["args"])[1:], self.line(got, 1), c[1]["kind"]),
                             (["procsub"], ["/tmp/x"], ["cat", "P"], "procsub"))
        with self.subTest("X28", raw="cat P > >(wc -l)"):
            got = self.exact("cat P > >(wc -l)")
            c = got["commands"]
            self.assertEqual(([r["kind"] for r in c[0]["redirects"]], self.line(got, 1), c[1]["kind"]),
                             (["procsub"], ["wc", "-l"], "procsub"))
        for raw, closer in (("(echo x) > P", ")"), ("{ echo x; } > P", "}"), ("for i in a; do :; done > P", "done"),
                            ("if true; then :; fi > P", "fi")):
            with self.subTest("X28", raw=raw):
                got = self.exact(raw)
                holders = [c for c in got["commands"] if c["redirects"]]
                self.assertEqual(len(holders), 1)
                self.assertEqual((holders[0]["command"], raw[holders[0]["span"][0]:].startswith(closer),
                                  self.targets(holders[0])), (None, True, [("write", "P")]))
                inside = [c["redirects"] for c in got["commands"] if c["command"]]
                self.assertEqual((len(inside) >= 1, [r for x in inside for r in x]), (True, []))
        with self.subTest("X62"):
            got = self.read("echo x 12>P")
            self.assertEqual((self.line(got, 0), [form(r) for r in got["commands"][0]["redirects"]]),
                             (["echo", "x", "12"], [("write", None, False, "P", True)]))
        for raw in ("echo x >{a,b}", "echo x > $EMPTY"):
            with self.subTest("X63", raw=raw):
                r = self.read(raw)["commands"][0]["redirects"]
                self.assertEqual([(x["kind"], x["target_unknown"]) for x in r], [("write", True)])
        with self.subTest("X77"):
            got = self.exact("cat <a>b")
            self.assertEqual([form(r) for r in got["commands"][0]["redirects"]],
                             [("read", None, False, "a", False), ("write", None, False, "b", False)])
            got = self.exact("echo a<(true) b>(true)")
            c = got["commands"]
            self.assertEqual(([a["marks"] for a in c[0]["args"]], [(self.line(got, k), c[k]["kind"]) for k in (1, 2)]),
                             ([["procsub"], ["procsub"]], [(["true"], "procsub"), (["true"], "procsub")]))
            got = self.exact("diff <(cat P)x /tmp/y")
            self.assertEqual((got["commands"][0]["args"][0]["marks"], self.line(got, 1)), (["procsub"], ["cat", "P"]))
            for raw, want in (("echo x &> P", ("write", None, True, "P", False)), ("echo x >& P", ("write", None, True, "P", False)),
                              ("echo x >| P", ("write", None, False, "P", False)), ("cat <<< P", ("herestring", None, False, "P", False))):
                self.assertEqual([form(r) for r in self.exact(raw)["commands"][0]["redirects"]], [want], raw)
        with self.subTest("redirect_form"):
            self.assertEqual(form(hook_read.redirect_form(">", "P")), ("write", None, False, "P", False))
            self.assertEqual(form(hook_read.redirect_form("2>&", "1")), ("dup", "2", False, "1", False))
            self.assertEqual(form(hook_read.redirect_form(">>&|", "f")), ("append", None, True, "f", True))
            self.assertEqual(hook_read.redirect_form("x", None)["kind"], "unknown")

    def test_unreadable_text_is_unknown_never_raises_and_is_fast(self):
        for raw in ('echo "unclosed', "echo 'x", "cat <<EOF<NL>body", "echo $(rm P", "echo \\", "echo a\x00b"):
            with self.subTest("X45", raw=raw):
                got = self.read(raw)
                self.assertTrue(got["unknown"])
                self.assertEqual(got["commands"], [])
        for value in (None, b"x'", 42):
            with self.subTest("X45", value=value):
                got = hook_read.shell_commands(value)
                self.assertEqual((bool(got["unknown"]), got["commands"]), (True, []))
        with self.subTest("X45", raw=""):
            self.assertEqual(self.read(""), {"unknown": None, "commands": []})
        for raw in ("(", ")", "echo ((", "x" * 3000, "\x01\x02", "{", "}", "((((", "))))", "$(((", "`", "<<", "a=(",
                    "case", "for", "if", "f()", "${", "$((1", "[[ a", "echo }", "<(", "=(x"):
            with self.subTest("R19", raw=raw[:20]):
                got = hook_read.shell_commands(raw, home=self.home)
                self.assertEqual(set(got), {"unknown", "commands"})
        for value in (None, 3, "x'"):
            with self.subTest("R19", word=value):
                self.assertIn("marks", hook_read.shell_word(value))
                self.assertIn("command", hook_read.command_position([], home=self.home))
        with self.subTest("X46", raw="echo $'a\\'b'; rm P"):
            self.unknown_or(self.read("echo $'a\\'b'; rm P"), lambda g: self.assertEqual(
                [self.line(g, k) for k in range(len(g["commands"]))], [["echo", None], ["rm", "P"]]))  # fix pass 4
        with self.subTest("X46", raw="echo $(( $(echo 1) + 1 ))"):
            self.unknown_or(self.read("echo $(( $(echo 1) + 1 ))"), lambda g: self.assertEqual(
                (self.line(g, 1), "arith" in g["commands"][0]["unknown"]), (["echo", "1"], True)))
        for raw in ("echo $'a\\'b' ; rm P ; echo \\'", "echo \"$(echo 'a\"b')\"; rm P # '"):
            with self.subTest("X46", raw=raw):
                self.unknown_or(self.read(raw), lambda g: self.assertEqual(
                    [self.values(c["args"]) for c in self.named(g, "rm")], [["P"]]))
        for raw in ("ls *(e:'rm P':)", "echo a(b)"):
            with self.subTest("X46", raw=raw):
                self.flagged(self.read(raw), "glob-qualifier")
        with self.subTest("X52", raw="echo $(echo c # )<NL>)"):
            self.unknown_or(self.read("echo $(echo c # )<NL>)"),
                            lambda g: self.assertEqual(self.line(g, 1), ["echo", "c"]))
        with self.subTest("X54", raw="echo \\$(touch m1)"):
            self.unknown_or(self.read("echo \\$(touch m1)"), lambda g: self.assertEqual(self.named(g, "touch"), []))
        with self.subTest("X57"):
            self.assertEqual(self.read("echo $(case x in x) echo y;; esac)")["unknown"], "shell-differs")
        for raw in ("echo /etc/hosts(e:'rm P':)", "echo a(e:'rm P':)", "ls x(N)"):
            with self.subTest("X70", raw=raw):
                self.flagged(self.read(raw), "glob-qualifier")
        with self.subTest("X70", raw="echo $((1*(2+3)))"):
            got = self.exact("echo $((1*(2+3)))")
            self.assertEqual(got["commands"][0]["unknown"], [])
        for raw in ("echo \"$(cat <<'EOF'<NL>a ) b<NL>EOF<NL>)\"", "echo $(cat <<EOF<NL>a ) b<NL>EOF<NL>)",
                    "git commit -m \"$(cat <<'EOF'<NL>fix it's<NL>EOF<NL>)\"", "echo \"$(printf x # it's<NL>)\"",
                    "echo \"$(cat <<'EOF'<NL>tail\\<NL>EOF<NL>)\""):
            with self.subTest("X74", raw=raw):
                self.assertEqual(self.read(raw)["unknown"], "shell-differs")
        with self.subTest("X74", raw="fix \"x\" done"):
            self.unknown_or(self.read("git commit -m \"$(cat <<'EOF'<NL>fix \"x\" done<NL>EOF<NL>)\""),
                            lambda g: self.assertEqual((self.line(g, 0), self.line(g, 1)), (["git", "commit", "-m", None],
                                                                                            ["cat"])))
        with self.subTest("X75"):
            self.assertEqual(self.read("cat <<EOF<NL>a\\<NL>b<NL>EOF")["unknown"], "parse-differs")
        for raw in ("rm D/x<1-9>y", "ls pod<->man", "ls pod<1->man", "ls pod<-5>man", "ls <->"):
            with self.subTest("X76", raw=raw):
                got = self.read(raw)
                self.flagged(got, "shell-differs")
                self.assertEqual([r for c in got["commands"] for r in c["redirects"]], [])
        for raw in ("exit 'PWD[$(rm P)]'", "return 'PWD[$(rm P)]'", "[ -t 'PWD[$(rm P)]' ]", "test -v 'PWD[$(rm P)]'",
                    "printf '%d\\n' 'PWD[$(rm P)]'", "for i in 1; do break 'PWD[$(rm P)]'; done"):
            with self.subTest("X78", raw=raw):
                got = self.read(raw)
                c = [c for c in got["commands"] if c["command"]][-1]
                self.assertEqual(("arith" in c["unknown"], "rewired" in c["unknown"]), (True, True))
        with self.subTest("X78", raw="exit"):
            self.assertEqual(self.read("exit 'PWD[$(rm P)]'")["commands"][0]["rewired_by"], [(0, "builtin")])
        for raw in ('printf "ab%n\\n" PATH; ls P', 'printf "%n" path; ls P'):
            with self.subTest("X79", raw=raw):
                c = self.read(raw)["commands"]
                self.assertEqual([(x["command"]["value"], "rewired" in x["unknown"], x["rewired_by"]) for x in c],
                                 [("printf", True, [(0, "builtin")]), ("ls", True, [(0, "builtin")])])
        for raw in ("[[ 'PWD[$(rm P)]' -eq 0 ]]", "(( 'PWD[$(rm P)]' ))", "repeat 'PWD[$(rm P)]' true"):
            with self.subTest("X80", raw=raw):
                self.flagged(self.read(raw), "arith")
        with self.subTest("X80", raw="[[ 3 -eq 3 ]] && echo ok"):
            got = self.exact("[[ 3 -eq 3 ]] && echo ok")
            self.assertEqual(([c["unknown"] for c in got["commands"]], self.named(got, "echo")[0]["args"][0]["value"]),
                             ([[], []], "ok"))
        for label, text in (("words", "a " * 7000), ("commands", "; ".join(["echo x"] * 2000)),
                            ("parentheses", "(" * 5000 + "rm x" + ")" * 5000),
                            ("substitutions", "$(" * 4500 + "x" + ")" * 4500), ("braces", "x=" + "a{b,c}" * 2300)):
            with self.subTest("X47", shape=label):
                start = time.perf_counter()
                got = hook_read.shell_commands(text, home=self.home)
                spent = time.perf_counter() - start
                self.assertLess(spent, 1.0)
                self.assertEqual(set(got), {"unknown", "commands"})
                if label == "words":
                    self.assertEqual((got["commands"][0]["command"]["value"], len(got["commands"][0]["args"])), ("a", 6999))
                if label == "commands":
                    self.assertEqual(len(got["commands"]), 2000)
        with self.subTest("Y7", raw="echo x=(e:'rm P':)"):  # fix pass 1, item 7: an array assignment's place only
            self.flagged(self.read("echo x=(e:'rm P':)"), "glob-qualifier")
        with self.subTest("Y7", raw="a=(x y); rm P"):
            self.unknown_or(self.read("a=(x y); rm P"),
                            lambda g: self.assertEqual([self.values(c["args"]) for c in self.named(g, "rm")], [["P"]]))
        with self.subTest("Y7", raw="declare -a a=(x y)"):
            self.unknown_or(self.read("declare -a a=(x y)"), lambda g: self.assertEqual(self.line(g, 0)[:2], ["declare", "-a"]))
        for raw in ("x='<D>(rm P)'; echo <D>{(e)x}; ls P", "x='/a(e:\"rm P\":)'; echo <D>{~x}; ls P"):  # item 12
            with self.subTest("Y12", raw=raw):
                got = self.read(raw)
                self.assertIn("shell-differs", self.named(got, "echo")[0]["unknown"])
                ls = self.named(got, "ls")[0]
                self.assertEqual(("rewired" in ls["unknown"], ls["rewired_by"]), (True, [(1, "arith")]))
        half = hook_read.TIME_LIMIT / 2

        def timed(text, limit):
            start = time.perf_counter()
            got = hook_read.shell_commands(text, home=self.home)
            self.assertLess(time.perf_counter() - start, limit)
            self.assertEqual(set(got), {"unknown", "commands"})
            return got
        for text, limit in (("echo {" + "," * 14000, 1.0), ("echo {" + "." * 14000, 1.0),
                            ("echo {" + "," * 14000 + "{a,b}", 1.0), ("echo {" + "," * 64000, half),
                            ("echo {" + "." * 64000, half)):  # items 13 to 15: no square cost
            with self.subTest("Y13", size=len(text), shape=text[6:7]):
                got = timed(text, limit)
                if got["unknown"] is None:
                    arg = got["commands"][0]["args"][0]
                    self.assertIn(arg["value"], (None, arg["raw"]))
        for text, limit in (("f(){ :;}\n" * 1600, 1.0), ("a()(:)\n" * 4000, half), ("a()(:)\n" * 9000, half)):
            with self.subTest("Y14", size=len(text)):
                timed(text, limit)
        for text, limit in (("read;" * 2800, 1.0), ("A=1;" * 3500, 1.0), (self.text("r<NL>" * 32000), half)):
            with self.subTest("Y15", size=len(text), shape=text[:2]):
                timed(text, limit)
        with self.subTest("Y15", shape="read; x100"):
            got = hook_read.shell_commands("read;" * 100, home=self.home)
            self.assertEqual((got["unknown"], len(got["commands"])), (None, 100))
        with self.subTest("Y16"):  # item 16: the two public helpers answer unknown, never raise
            for target in ({"raw": "x"}, {}):
                form = hook_read.redirect_form(">", target)
                self.assertEqual((form["kind"], form["target_unknown"]), ("unknown", True))
            for words, options in (([{"raw": "x"}], {}), ([{"raw": "x", "value": 3, "marks": None}], {}),
                                   ([{"raw": "x", "value": "x"}], {"home": 3, "depth": "x"})):
                found = hook_read.command_position(words, **options)
                self.assertIn("command", found)
                self.assertTrue(found["unknown"])
        for raw in ("arr=(<NL>  a  # it's the first<NL>  b<NL>)<NL> rm P", "x=(a #'<NL> b)",
                    "echo a(b #'<NL>)"):  # fix pass 2, item 1: a quote in a comment never stalls the reader
            with self.subTest("Z1", raw=raw):
                got = self.bounded(lambda: self.read(raw), 1.0)
                self.assertEqual(set(got), {"unknown", "commands"})
                if raw.startswith("arr"):
                    self.unknown_or(got, lambda g: self.assertEqual([self.values(c["args"]) for c in self.named(g, "rm")],
                                                                    [["P"]]))
                if raw.startswith("echo"):
                    self.flagged(got, "glob-qualifier")
        with self.subTest("Z1", word="#<D>-'=<"):
            word = self.bounded(lambda: hook_read.shell_word("#$-'=<"), 1.0)
            self.assertEqual((word["value"], "shell-differs" in word["marks"]), (None, True))
        with self.subTest("Z1", word="#<D>-'=< pattern"):  # the part after a quote that never closes is unknown
            self.assertEqual(hook_read.shell_word("#$-'=<")["pattern"], "*")  # fix pass 4: `*` for every unknown
        with self.subTest("Z1", raw="x=(a # c<NL> b); rm P"):
            self.assertEqual([self.values(c["args"]) for c in self.named(self.read("x=(a # c<NL> b); rm P"), "rm")],
                             [["P"]])
        for raw in ("x='/a(e:1:)'; echo <D><T>x; ls P", "x='<D>(rm P)'; echo <D>{<D>{(e)x}}; ls P",
                    "x='<D>(rm P)'; echo <D>{y:-<D>{(e)x}}; ls P"):  # item 4: every zsh form that runs a value
            with self.subTest("Z4", raw=raw):
                got = self.read(raw)
                self.assertIn("shell-differs", self.named(got, "echo")[0]["unknown"])
                ls = self.named(got, "ls")[0]
                self.assertEqual(("rewired" in ls["unknown"], ls["rewired_by"]), (True, [(1, "arith")]))
        with self.subTest("K16", shape="a() chain"):  # fix pass 3, item 7: the value first, then the time
            got = self.bounded(lambda: hook_read.shell_commands("a() " * 16000 + "x", home=self.home), 30.0,
                               alarm_after=30.0)
            self.assertEqual(got["unknown"], "too-many-functions")
            self.bounded(lambda: hook_read.shell_commands("a() " * 16000 + "x", home=self.home), 1.0)
            self.assertLess(self.fastest("a() " * 16000 + "x"), 6 * self.fastest("a() " * 4000 + "x") + 0.05)
        for text, unknown in (("a() " * 250 + "r;" * 20000, "rewired-limit"),
                              ("a() " * 250 + "{ " + "r;" * 20000 + " }", "rewired-limit"),
                              ("a() " * 257 + "r;" * 20000, "too-many-functions")):  # item 8: just below the ceiling
            with self.subTest("K17", size=len(text), start=text[-6:]):
                got = self.bounded(lambda: hook_read.shell_commands(text, home=self.home), 4.0, alarm_after=10.0)
                self.assertEqual(got["unknown"], unknown)
        with self.subTest("Z7", shape="closed definitions"):
            got = hook_read.shell_commands("a() { :; }\n" * 100, home=self.home)
            self.assertEqual((got["unknown"], len(got["commands"])), (None, 100))
        with self.subTest("Z8", shape="brace word"):  # item 8: the timed shapes are held by value and by ratio
            arg = hook_read.shell_commands("echo {" + "," * 14000, home=self.home)["commands"][0]["args"][0]
            self.assertEqual((arg["value"], "shell-differs" in arg["marks"]), (None, True))  # fix pass 4: no `}`
        with self.subTest("Z8", shape="r lines"):
            self.assertEqual(hook_read.shell_commands(self.text("r<NL>" * 32000), home=self.home)["unknown"],
                             "rewired-limit")
        with self.subTest("Z8", shape="a()(:) ratio"):
            self.assertLess(self.fastest("a()(:)\n" * 9000), 3 * self.fastest("a()(:)\n" * 4500) + 0.05)


class RefusingKinds:
    """A stand-in for WRITE_KINDS whose membership test raises, so the new branch fails inside the guards."""

    def __contains__(self, item):
        raise RuntimeError("kinds unreadable")


class GuardWiringTests(unittest.TestCase):
    """The shared reading wired into the evidence guards (evidence_hit, writes_to, cd_seal_write, shell_write_hit):
    what the reader reads exactly is judged, what it does not know is left as it was. Commands are judged as text by
    decide (judged for a subagent) and never run; the root, the home and the project are temporary folders.
    `<P>` is a session transcript under the root (guard 3), `<PS>` the project's seal folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.proj = self.tmp / "root", self.tmp / "home", self.tmp / "proj"
        for d in (self.root, self.home, self.proj):
            d.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.seal = self.proj / ".improve" / "state" / "dispatch-seal"
        self.seal.mkdir(parents=True)  # a project with seals (guard 14 scope)
        r, state = str(self.root), str(self.proj / ".improve" / "state")
        self.P = r + "/projects/-p/s1.jsonl"
        self.guarded = ((self.P, 3), (r + "/state/lanes/l.jsonl", 6), (r + "/plugins/installed_plugins.json", 8),
                        (r + "/scripts/devenv_engine.py", 12), (r + "/state/context-guard/s1.json", 13),
                        (str(self.seal) + "/x.json", 14))
        self.EX, self.RR = state + "/review-exemptions.tsv", state + "/review-rounds.tsv"
        self.BASE = r + "/state/devenv-baseline.json"

    def fill(self, text):
        return text.replace("<PS>", str(self.seal)).replace("<P>", self.P).replace("<root>", str(self.root)) \
            .replace("<proj>", str(self.proj))

    def judge(self, command, subagent=False, cwd=None):
        """(decision, counter guard, reason) for one Bash call."""
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "hook_event_name": "PreToolUse",
                "tool_name": "Bash", "tool_input": {"command": self.fill(command)}, "cwd": str(cwd or self.proj)}
        if subagent:
            data.update(agent_id="a0123456789abcdef", agent_type="general-purpose")
        out, counters, _ = (hook_read.judged if subagent else hook_read.decide)(data, str(self.root))
        spec = (out or {}).get("hookSpecificOutput") or {}
        return (spec.get("permissionDecision") or "allow", (counters or {}).get("guard"),
                spec.get("permissionDecisionReason") or "")

    def refused(self, command, guard, cwd=None, both=True):
        """A refusal by `guard` (any guard when None), in the main session and, when `both`, in a subagent."""
        for subagent in (False, True) if both else (False,):
            with self.subTest(command=command, subagent=subagent):
                decision, got, _ = self.judge(command, subagent, cwd)
                self.assertEqual(decision, "deny")
                if guard is not None:
                    self.assertEqual(got, guard)

    def passes(self, command, cwd=None):
        with self.subTest(allowed=command):
            self.assertEqual(self.judge(command, cwd=cwd)[0], "allow")

    def klass(self, command):
        """The class shell_write_hit names for a command, with a test rule that accepts a word holding <P>."""
        # wrgap-u2b: the reading carries the text the spelling is checked on (`cut`), here the command as written
        p, text = self.P.lower(), self.fill(command)
        return hook_read.shell_write_hit(dict(hook_read.shell_commands(text), cut=text), lambda token: p in token,
                                         None, frozenset())

    def test_redirection_forms_that_write_are_refused(self):
        bq = chr(96)
        forms = ("echo x ->{}", "echo x -> {}", "echo x 1<>{}", "ls <>{}", "echo x >>& {}", "echo x >&| {}",
                 "echo x >&{}", "echo x >& {}", "echo x >!{}", "echo x >! {}", "echo x >>! {}")
        for form in forms:
            for target, guard in self.guarded:
                self.refused(form.format(target), guard)
        self.refused("echo $(echo x -><P>)", 3)
        self.refused("echo " + bq + "echo x -><P>" + bq, 3)
        self.refused("echo x -><root>/STATE/context-guard/s1.json", 13)
        self.refused("echo x ->~/.claude/projects/-p/s1.jsonl", 3)  # the root is outside the home: only `~` matches
        lanes = self.root / "state" / "lanes"
        lanes.mkdir(parents=True)
        with open(lanes / "proj-12345678.jsonl", "w", encoding="utf-8", newline="\n") as f:
            f.write("{}\n")
        links = self.tmp / "links"
        links.mkdir()
        os.link(lanes / "proj-12345678.jsonl", links / "alias.json")
        for command, guard in (("echo x ->" + self.EX, 4), ("echo x >&" + self.RR, 10),
                               ("echo x ->" + self.BASE, 5), ("echo x ->" + str(links / "alias.json"), 9)):
            self.refused(command, guard)
        self.refused("(echo x) >&<P>", 3)  # after a close a word is a syntax error (`(echo x) ->P` is unknown)
        self.refused("{ echo x; } >&<P>", 3)
        plain = self.tmp / "plain"  # no repository and no seal folder: outside the scope of the seals
        plain.mkdir()
        self.refused("echo x ->" + str(self.tmp / "other" / ".improve" / "state" / "dispatch-seal" / "x.json"), 14,
                     cwd=plain)
        for tail in ("echo ->x", "echo hi 1<>.git", "ls >>&ls", "echo hi >&|cat", "ls <>f"):
            self.refused("cd <PS> && " + tail, 14, both=False)
        for command in ("echo rm <P>", "cat <P>", "cat <P> 2>&1", "cat <P> >&2", "cat <P> 2>/dev/null",
                        "cat <P> 3>&1-", "cat <P> >&-", "cat <<P>", "diff <(cat <P>) /tmp/x", "cat <P> > >(wc -l)",
                        'cat <P> > "$HOME/out.txt"', 'grep -n "->" <P>', 'echo "-><P>"', "echo x ->/tmp/o",
                        "cd <PS> && ls -la", "cd <PS> && cat <f"):
            self.passes(command)

    def test_commands_inside_subshells_groups_and_substitutions_are_judged(self):
        for command in ("(rm <P>)", "( rm <P> )", "true && (rm <P>)", "echo a; (rm <P>)", "(echo x -><P>)",
                        "{ echo x -><P>; }", "true && { rm <P>; }", "sh -c 'rm <P>'", 'echo "$(rm <P>)"',
                        "rm $(echo <P>)", 'rm "$(echo <P>)"', "{ rm <P>; }",
                        "(rm ~/.claude/projects/-p/s1.jsonl)"):  # an argument's `~` spelling matches as written
            self.refused(command, 3)
        for command in ("(cat <P>)", "( ls <P> )", "(cd <proj> && ls)", "echo $(cat <P>)", "wc -l $(echo <P>)"):
            self.passes(command)

    def test_the_real_command_after_keywords_wrappers_and_quoted_assignments_is_judged(self):
        for command in ("if rm <P>; then :; fi", "! rm <P>", "timeout 5 rm <P>", "timeout -s KILL 5 rm <P>",
                        "nice -n 10 rm <P>", "env -u X rm <P>", "env -u X -u Y rm <P>", "sudo -u U rm <P>",
                        "exec -a x rm <P>", "env -S'rm <P>'", "env --split-string='rm <P>'", 'x="a b" rm <P>',
                        "x=\"a b\" y='c d' rm <P>", "timeout 5 uv run rm <P>"):
            self.refused(command, 3)
        self.refused('x="a b" rm -rf <root>/state', None)  # a folder above several guarded ones
        for command in ("timeout 5 uv run cat <P>", "env -u X cat <P>", "sudo -u U ls <P>",
                        "if true; then cat <P>; fi", "time ls <P>", "nice -n 10 cat <P>", "env -S'ls <P>'",
                        'x="a b" rm -rf /tmp/x', 'git commit -m "a b"'):
            self.passes(command)

    def test_reads_data_and_old_refusals_hold_and_an_error_never_skips_a_guard(self):
        nl = chr(10)
        for command in ("echo 'x > <P>'", "grep 'x > <P>' notes.md", "cat > /tmp/n.md <<'X'" + nl + "rm <P>" + nl + "X",
                        "cat <P> 2>&1", "uv run python3 -c \"print('a > <P>')\""):
            self.passes(command)
        for command in ("rm <P>", "echo x > <P>", "echo x >> <P>"):
            self.refused(command, 3)
        carry = f"{sys.executable} {ROOT / 'scripts' / 'handoff_state.py'} {self.proj} --carry {self.root}/handoffs/h.tmp"
        self.assertEqual(hook_read.evidence_hit("Bash", {"command": carry}, str(self.root), str(self.proj)), 0)
        self.assertEqual(self.klass("echo x -><P>"), "known-target")
        self.assertEqual(self.klass("(rm <P>)"), "known-inner")
        self.assertEqual(self.klass('X="a b" rm <P>'), "uncertain-name")  # wrgap-u2b: the name rule now decides

        def later_guards_answer():
            for command, guard in (("echo x > " + self.BASE, 5), ("echo x > " + self.RR, 10),
                                   ("cd <PS> && rm x", 14), ("cd <PS> && rm x 2>/dev/null", 14)):
                with self.subTest(command=command):
                    self.assertEqual(self.judge(command)[:2], ("deny", guard))
            self.passes("echo x")
        with mock.patch.object(hook_read, "shell_commands", side_effect=RuntimeError("reader down")):
            later_guards_answer()
        with mock.patch.object(hook_read, "WRITE_KINDS", RefusingKinds()):
            later_guards_answer()
        text = "; ".join(["echo a"] * 1800)  # about 14 KB with no guarded word: the new branch reads every guard through
        for command, decision in ((text, "allow"), (text + "; rm <P>", "deny")):
            with self.subTest(size=len(command), decision=decision):
                got = self.judge(command, subagent=True)
                self.assertEqual(got[0], decision)
                self.assertNotIn("no decision within", got[2])
                if decision == "allow":
                    self.assertNotEqual(got[1], 17)

    # The name rule: what the shared reading does not know is a write when the text without its data spells a
    # guarded path. `<E>` below is the engine entry script under the root (guard 12).
    E = "<root>/scripts/devenv_engine.py"

    def test_uncertain_commands_that_name_a_guarded_path_are_refused(self):
        folder, cmd = str(Path(self.P).parent), chr(36) + "CMD"
        for command, guard in (('X="a b" cat <P>', 3), ("X=1 ls <P>", 3), ('X="a b" rm <P>', 3),
                               ("[ -f x ]; (rm <P>)", 3), ("echo a; (X=1 cat <P>)", 3),  # only an inner one unsure
                               (cmd + " <P>", 3), ("D=" + folder + "; rm $D/s1.jsonl", 3),
                               ("C=x; python3 " + self.E + " lanes table", 12),
                               ("D=x python3 " + self.E + " lanes table", 12),
                               # refused before this unit too (the old reading)
                               ("find " + folder + " -name '*.jsonl' -exec rm {} +", 3), ("alias x=y; rm <P>", 3),
                               ('X="a b" rm -rf <root>/state', 6), ("alias ls=rm; ls <P>", 3),
                               # the whole text is not known (an open quote)
                               ('X="a b rm -rf <root>/state/lanes', 6)):
            self.refused(command, guard)
        for command in ('X="a b" rm -rf /tmp/x', "[ -f x ]; cat /tmp/x", cmd + " /tmp/x", "find build -exec rm {} +",
                        'GIT_PAGER="less -R" git log', 'X="a b rm -rf /tmp/x'):
            self.passes(command)

    def test_unknown_targets_and_unknown_words_of_write_commands_are_judged_by_name(self):
        for command, guard in (('cat <P> > "$(mktemp)"', 3), ("cat <P>; echo x > $V", 3), ('cat <P>; rm "$V"', 3),
                               ('timeout 5 cp "$V" <P>', 3), ("cp <proj>/.improve/state/review-* /tmp/copy/", 14),
                               ("rm --opt=~/.claude/projects/-p/s1.jsonl", 3),  # a zsh option word
                               ("rm $(ls <P>*)", 3)):  # refused before this unit too
            self.refused(command, guard)
        # after a change into the seal folder (main session): a text not known, and a write refused before too
        # the improve root is a guarded folder the text does not spell: a write with an unknown target, a redirection
        # of an unknown form and a text not known (simple forms the old reading passes) each refuse alone
        for command in ("cd <PS> && cat x 'open", 'cd <PS> && echo x > "$V"', 'cd <proj>/.improve && cat x <>"$V"',
                        "cd <proj>/.improve && cat x <&cat", "cd <proj>/.improve && echo x ;;"):
            self.refused(command, 14, both=False)
        for command in ("echo x > $V", 'cat <P> "$X"', 'rm "$V"', 'echo x > "$(mktemp)"', 'cp /tmp/a "$V"',
                        'cd <PS> && cat "$V"', "find ${HOME}/.claude/projects -name x",
                        "git log @{u}.. -- <proj>/.improve/state/review-rounds.tsv"):  # no zsh option word
            self.passes(command)

    def test_commands_behind_a_runner_are_read_again_or_judged_by_name(self):
        for command in ("uv run nice -n 5 rm <P>", "timeout 5 uv run timeout 5 rm <P>", "uv run --directory /x rm <P>",
                        "uv run uv run rm <P>", "uv run --no-project python3 x.py <P>"):
            self.refused(command, 3)
        for command in ("uv run nice -n 5 cat <P>", "uv run cat <P>", "uv run --directory /x pytest",
                        "uv run --no-project python3 -c \"print('a > <P>')\""):
            self.passes(command)

    def test_name_classes_are_named_and_quoted_data_is_not_spelled(self):
        for command, name in (("echo x -><P>", "known-target"), ("(rm <P>)", "known-inner"),
                              (chr(36) + "CMD <P>", "uncertain-name"), ('X="a b rm <P>', "text-unknown")):
            with self.subTest(command=command):
                self.assertEqual(self.klass(command), name)
        zsh = "rm --opt=~/.claude/projects/-p/s1.jsonl"
        self.assertEqual(hook_read.shell_write_hit(dict(hook_read.shell_commands(zsh), cut=zsh),
                                                   lambda token: token.startswith("~/.claude/projects/"), None,
                                                   frozenset()), "zsh-option")
        # a guarded spelling only in data (a known quoted argument with a blank, a quoted heredoc body) is not spelled,
        # in a text the old reading follows or not; `pt` is the real projects folder as a command spells it
        nl, pt = chr(10), "~/.claude/projects/-p/s1.jsonl"
        for command in ("git commit -m \"$(cat <<'EOF'" + nl + "fix: note review-rounds.tsv and the seal folder" + nl +
                        "EOF" + nl + ")\"", "printf '%s\\n' 'see review-rounds.tsv here'",
                        'echo "see ' + pt + '" > "$LOG"', "X=1 grep 'a b " + pt + "' notes.md",
                        "echo 'x > " + pt + "' > \"$V\"", "cat > \"$V\" <<'Q'" + nl + "rm <P>" + nl + "Q"):
            for subagent in (False, True):
                with self.subTest(allowed=command, subagent=subagent):
                    self.assertEqual(self.judge(command, subagent)[0], "allow")
        # main session only: a subagent's glob in a write-capable command was refused before this unit (guard 14)
        self.passes('git add tests/*.py && git commit -m "fix: review-rounds.tsv note"')
        # refused before this unit too: the old reading keeps a heredoc body that spells the real projects folder
        self.refused("cat > \"$V\" <<'Q'" + nl + "rm " + pt + nl + "Q", 3)
        # the same spelling where a shell or another program runs it, or not known as data, is spelled
        for command in ("X=1 sh -c 'cat " + pt + "'", "X=1 cat <<EOF" + nl + pt + nl + "EOF",
                        'X=1 grep "$(echo ' + pt + ')" f', "printf 'cat " + pt + "\\n' | sh",
                        'alias ls=rm; ls "' + pt + '"'):
            self.refused(command, 3)
        # inside a place that runs text, read again from a shell text (its words placed in that text), or after a
        # renaming cause or a function: never taken out; `q` is long enough to cover <PT> in the outer text
        q, cmd = '"' + " ".join(["x"] * 20) + '"', chr(36) + "CMD " + pt + "; sh -c "
        for command in ("$(echo 'rm " + pt + "')", "C=rm; trap '$C " + pt + "' EXIT", cmd + "'(: " + q + ")'",
                        cmd + "'echo \"$(echo " + q + ")\"'", cmd + "'{ : " + q + "; }'",
                        cmd + "'(cat <<\"Q\"" + nl + q + nl + "Q" + nl + ")'", "alias x=eval; x 'rm " + pt + "'",
                        "f() { eval \"$1\"; }; f 'rm " + pt + "'"):
            self.refused(command, 3)
        # a text with a place that runs text anywhere in it (beside, below or after the data) loses no data: a pipe
        # into a shell, an output process substitution or descriptor, a value kept and run later, a shell behind an
        # unknown program, a file written and run in the same call
        run, progs = "'c=rm; $c " + pt + "'", ("stdbuf -o0", "setsid", "chroot /", "caffeinate", "arch -arm64",
                                              "sandbox-exec -n x", "strace -o /tmp/o", "ionice -c3", "taskset 1",
                                              "runuser -u x --", "nsenter -t 1", "firejail", "unbuffer")
        for command in (("{ echo " + run + "; } | sh", "(echo " + run + ") | sh", "if true; then echo " + run + "; fi | sh",
                         "{ cat <<'Q'" + nl + "c=rm; $c " + pt + nl + "Q" + nl + "} | sh",
                         "echo 'rm " + pt + "' > >(sh)", "X=1 echo 'rm " + pt + " x' 1> >(sh)",
                         "X=1 echo 'rm " + pt + " x' >> >(sh)", "X=1 echo 'rm " + pt + " x' &> >(sh)",
                         "X=1 echo 'rm " + pt + " x' 2>&1 > >(bash -s)", "printf 'rm " + pt + "\\n' > >(bash)",
                         "{ X=1 echo 'rm " + pt + " x'; } > >(sh)", "X=1 echo 'rm " + pt + " x' > /dev/fd/3 3> >(sh)",
                         "X=1 exec 3> >(sh); echo 'rm " + pt + " y' >&3",
                         "tee >(sh) <<'Q'" + nl + "c=rm; $c " + pt + nl + "Q",
                         "cat <<'Q' > >(sh)" + nl + "c=rm; $c " + pt + nl + "Q", ". <(echo " + run + "; echo)",
                         "set -- 'rm " + pt + " y'; $1", "set -- 'rm " + pt + " y'; \"$@\"",
                         "set -- 'rm " + pt + " y'; eval \"$1\"", "set -- " + run + "; eval \"$1\"",
                         "export C='rm " + pt + " y'; $C", "export V=" + run + "; eval \"$V\"",
                         "readonly C='rm " + pt + " y'; $C", "readonly V=" + run + "; eval \"$V\"",
                         "printf -v C '%s' 'rm " + pt + " y'; $C", "printf -v V '%s' " + run + "; eval \"$V\"",
                         "true " + run + "; eval \"$_\"", "export V=\"$(echo " + run + ")\"; eval \"$V\"")
                        + tuple("X=1 " + p + " bash -c 'rm " + pt + " x'" for p in progs)
                        + ("X=1 echo 'rm " + pt + " x' > /tmp/x.sh; sh /tmp/x.sh",
                           # a word after a wrapper whose value is not known: the reader marks it and names no command
                           "export V=" + run + "; nohup $SHELL -c \"$V\"", "export C='rm " + pt + " y'; command $C",
                           "export C='rm " + pt + " y'; env $C", "export C='rm " + pt + " y'; timeout $T $C",
                           # the dot builtin reads a file as source does
                           "X=1 echo 'rm " + pt + " y' > /tmp/q; . /tmp/q",
                           # marks the reader leaves (a backtick escape, arithmetic): refused before too
                           "set -- " + run + "; : " + chr(96) + "eval \"\\$1\"" + chr(96),
                           "set -- 'a[$(rm " + pt + ")]'; (( $1 ))",
                           # refused before too: a text the reader reads
                           "echo " + run + " | { sh; }", "for c in " + run + "; do eval \"$c\"; done",
                           "C='rm " + pt + " y'; $C",
                           # a builtin that keeps its arguments (the shell may run them itself), a word after a
                           # wrapper whose value is not known, a program this reader does not know running a variable
                           "export PS4='$(c=rm; $c " + pt + ") '; set -x; :",
                           "export PS4='$(c=rm; $c " + pt + ") '; setopt promptsubst xtrace; :",
                           "readonly PS4='$(c=rm; $c " + pt + ") '; set -x; :", "export PROMPT_COMMAND='rm " + pt + " y'; :",
                           "print -v PS4 '$(c=rm; $c " + pt + ") '; set -x; :",
                           "printf -v PS4 '%s' '$(c=rm; $c " + pt + ") '; set -x; :")
                        + tuple("set -- 'rm " + pt + " y'; " + w for w in ("command $1", "env \"$@\"", "nice $1", "sudo $1"))
                        + tuple("echo 'rm " + pt + " y' | " + w for w in ("command $SHELL", "env $SHELL", "nohup $SHELL"))
                        + tuple("export C='rm " + pt + " y'; " + p + " $C"
                                for p in ("caffeinate", "setsid", "stdbuf -o0", "strace -o /dev/null", "arch -arm64", "watch"))
                        + ("printf -v C '%s' 'rm " + pt + " y'; setsid $C", "export C='rm " + pt + " y'; (( 1 )); caffeinate $C",
                           "export C='rm " + pt + " y'; PATH=/tmp/bin caffeinate $C",
                           # a zsh module loaded in the call adds builtins the reader does not know: nothing is taken out
                           "zmodload zsh/datetime; strftime -s PS4 '$(c=rm; $c " + pt + ") ' 0; set -x; :",
                           "zmodload zsh/zpty; zpty w 'rm " + pt + " y'",
                           # a mark the reader leaves (the shells read `|&` apart): the old cut keeps the data too
                           "echo 'x > " + pt + " y' |& cat",
                           # refused before too
                           "export V='a[$(rm " + pt + ")]'; [[ $V -eq 1 ]]", "PS4='$(rm " + pt + ") '; set -x; :",
                           "export ENV_VAR='rm " + pt + " y'; trap \"$ENV_VAR\" EXIT",
                           "printf -v V '%s' 'rm " + pt + " y'; ${V}")):
            self.refused(command, 3)
        # an assignment alone runs nothing: the data of the command after it is still taken out; so for an outside
        # program, echo and printf without -v
        for command in ('X=1; git commit -m "fix: note ' + pt + ' here"',
                        'git commit -m "docs: mention review-rounds.tsv in notes"',
                        'X=1 git commit -m "docs: mention review-rounds.tsv here"', 'grep -n "see review-rounds.tsv here" "$F"',
                        'for f in *.md; do grep -l "see review-rounds.tsv here" "$f"; done',
                        'echo "see review-rounds.tsv here" >> "$LOG"', "printf '%s\\n' \"see review-rounds.tsv here\" \"$X\"",
                        '[ -f "$F" ] && echo "see review-rounds.tsv here"',
                        'git commit -m "fix: note review-rounds.tsv here" -- "$FILE"',
                        'cat "$F" | grep "see review-rounds.tsv here"', 'set -e; grep -n "see review-rounds.tsv here" notes.md',
                        'git log --grep "see review-rounds.tsv here" -- "$@"'):
            for subagent in (False, True):
                with self.subTest(allowed=command, subagent=subagent):
                    self.assertEqual(self.judge(command, subagent)[0], "allow")
        self.refused("X=\"$Y\" printf '%s' 'x > <P>'", 3)  # refused before this unit too

    def test_the_name_rule_never_skips_a_guard_and_reads_the_text_once(self):
        for command in ("rm <P>", "echo x > <P>"):
            self.refused(command, 3)
        with mock.patch.object(hook_read, "shell_commands", side_effect=RuntimeError("reader down")):
            for command, guard in (("echo x > " + self.BASE, 5), ("echo x > " + self.RR, 10),
                                   ('timeout 5 cp "$V" <P>', 3)):  # only the whole text rule reads the last one
                self.refused(command, guard)
            for subagent in (False, True):
                with self.subTest(allowed="echo x", subagent=subagent):
                    self.assertEqual(self.judge("echo x", subagent)[0], "allow")
        # an error in the name rule: the write-capable check fails on a text the known words do not refuse
        with mock.patch.object(hook_read, "WRITE_CAPABLE", RefusingKinds(), create=True):
            self.refused('cat <P>; rm "$V"', 3)

        def broken(token):
            raise RuntimeError("rule unreadable")
        text = self.fill('cat <P>; rm "$V"')
        self.assertEqual(hook_read.shell_write_hit(dict(hook_read.shell_commands(text), cut=text), broken, None,
                                                   frozenset()), "text-unknown")
        text = "; ".join(['rm "$V"'] * 1600)  # about 14 KB of commands with an unknown word and no guarded spelling
        for command, decision in ((text, "allow"), (text + "; rm <P>", "deny")):
            with self.subTest(size=len(command), decision=decision):
                got = self.judge(command, subagent=True)
                self.assertEqual(got[0], decision)
                self.assertNotIn("no decision within", got[2])
                if decision == "allow":
                    self.assertNotEqual(got[1], 17)
        self.assertIn("cannot read exactly", self.judge("C=x; python3 " + self.E + " lanes table", subagent=True)[2])


if __name__ == "__main__":
    unittest.main()
