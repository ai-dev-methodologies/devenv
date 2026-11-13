"""Tests for scripts/publish_check.py: the check before a public push (P0 to P3).

Every case builds a git repository in a temporary folder, with git's global and system configuration shut out. Its
forbidden list file (`tests/test_docs.py`, the default `--forbidden`) holds made-up words that this file builds from
parts at run time, so no real forbidden word, personal path or address appears here. Addresses use the reserved
`example.invalid` domain.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "publish_check.py"
WORD_A = "zeb" + "rafish"  # a label of the base list
WORD_B = "quo" + "kkaroo"  # a label only a later list adds
GOOD = "keep" + "@example.invalid"
OTHER = "someone" + "@example.invalid"
SHORT_ADDRESS = "x" + "@" + "y"
F_A, F_B = "F01", "F02"  # the output names a label by its place in the merged list, never by its text
NOTE = "publish: note "
EXEMPT_ALLOWED = 'def forbidden_exempt(rel, label, line):\n    return rel.startswith("allowed/")\n'
EXEMPT_ALL = "def forbidden_exempt(rel, label, line):\n    return True\n"


def list_file(words, exempt=EXEMPT_ALLOWED, extra="", split=False):
    """split: each word built from two parts, so the list file does not match its own list."""
    rows = "".join((f"    ({w[:3]!r} + {w[3:]!r}, re.compile({w[:3]!r} + {w[3:]!r})),\n" if split else
                    f"    ({w!r}, re.compile({w!r})),\n") for w in words)
    return f"import re\n{extra}\nFORBIDDEN = [\n{rows}]\n\n\n{exempt}"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        config = self.tmp / "gitconfig"
        with config.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("")
        self.env = dict(os.environ, HOME=str(self.tmp), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(config),
                        GIT_AUTHOR_NAME="Dev", GIT_COMMITTER_NAME="Dev", GIT_AUTHOR_EMAIL=GOOD,
                        GIT_COMMITTER_EMAIL=GOOD)
        self.top = self.tmp / "repo"
        self.top.mkdir()
        self.git("init", "-q")
        self.git("checkout", "-q", "-b", "main")
        self.write("tests/test_docs.py", list_file([WORD_A]))
        self.write("README.md", "hello\n")
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args, env=None):
        return subprocess.run(["git", "-C", str(self.top), *args], capture_output=True, text=True, encoding="utf-8",
                              check=True, env=env or self.env)

    def write(self, rel, text):
        path = self.top / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def commit(self, message="change", author=GOOD, committer=GOOD, files=None, author_name="Dev",
               committer_name="Dev"):
        for rel, text in (files or {}).items():
            self.write(rel, text)
        self.git("add", "-A", "-f")
        env = dict(self.env, GIT_AUTHOR_EMAIL=author, GIT_COMMITTER_EMAIL=committer, GIT_AUTHOR_NAME=author_name,
                   GIT_COMMITTER_NAME=committer_name)
        self.git("commit", "-q", "--allow-empty", "-m", message, env=env)
        return self.git("rev-parse", "HEAD").stdout.strip()[:7]

    def run_check(self, *extra, base="origin/main", email=GOOD, cwd=None):
        args = [sys.executable, str(SCRIPT), *(["--base", base] if base else []),
                *(["--email", email] if email else []), *extra]
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", cwd=str(cwd or self.top),
                              env=self.env, timeout=120)

    def fails(self, *extra, code=6, **kw):
        proc = self.run_check(*extra, **kw)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(lines and all(ln.startswith("publish: ") for ln in lines), proc.stdout)
        return lines

    def passes(self, *extra, **kw):
        proc = self.run_check(*extra, **kw)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout.splitlines()

    def short(self, rev):
        return self.git("rev-parse", "--short=7", rev).stdout.strip()

    def pass_line(self, commits, labels=1, at="base and HEAD", base="origin/main", rel="tests/test_docs.py"):
        return (f"publish: PASS {commits} commits {base}..HEAD (base {self.short(base)}, HEAD {self.short('HEAD')}), "
                f"list {rel} at {at}, {labels} labels")

    def found(self, lines):
        """The finding lines, without the notes."""
        return [ln for ln in lines if not ln.startswith(NOTE)]


class BaseTests(Case):
    def test_missing_base_exits_3(self):
        self.commit(files={"a.md": "clean\n"})
        self.assertEqual(["publish: base origin/nope does not resolve"], self.fails(base="origin/nope", code=3))
        self.assertEqual(["publish: base HEAD~9 does not resolve"], self.fails(base="HEAD~9", code=3))
        outside = self.tmp / "outside"
        outside.mkdir()
        lines = self.fails(cwd=outside, code=3)
        self.assertIn("not in a git repository", lines[0])

    def test_clean_range_passes_and_an_empty_range_passes(self):
        self.assertEqual([self.pass_line(0)], self.passes())
        self.commit(files={"a.md": "clean\n"})
        self.assertEqual([self.pass_line(1)], self.passes())

    def test_usage(self):
        self.assertEqual(2, self.run_check(email=None).returncode)
        self.assertEqual(2, self.run_check(base=None).returncode)
        self.assertEqual(2, self.run_check("--what").returncode)
        self.assertEqual(2, self.run_check(email="  ").returncode)
        self.assertEqual(2, self.run_check("--forbidden", str(self.tmp / "elsewhere.py")).returncode)


class ForbiddenTests(Case):
    def test_forbidden_in_added_line_message_and_path(self):
        c = self.commit(f"add the {WORD_A} notes", files={"notes/a.md": f"one\nsee {WORD_A} here\n",
                                                          f"docs/{WORD_A}.md": "clean\n",
                                                          "allowed/b.md": f"{WORD_A}\n"})
        lines = self.fails()
        self.assertEqual(sorted([f"publish: {c} message:{F_A}", f"publish: {c} path:{F_A}",
                                 f"publish: {c} notes/a.md:{F_A}"]), sorted(self.found(lines)))
        self.assertIn(f"{NOTE}exempt {F_A} 1 by base", lines, "the line of allowed/b.md")
        self.assertNotIn("here", "\n".join(lines), "only the label number, never the line")

    def test_a_line_added_then_removed_in_the_range_is_caught(self):
        c1 = self.commit(files={"a.md": f"{WORD_A}\n"})
        self.commit(files={"a.md": "clean\n"})
        self.assertEqual([f"publish: {c1} a.md:{F_A}"], self.fails())

    def test_list_read_from_base_not_head(self):
        """A range cannot shrink the list nor widen the exemptions: base and HEAD labels count, base exemptions only."""
        c = self.commit(files={"tests/test_docs.py": list_file([], exempt=EXEMPT_ALL),
                               "other/x.md": f"{WORD_A}\n", "allowed/y.md": f"{WORD_A}\n"})
        self.assertEqual([f"publish: {c} other/x.md:{F_A}"], self.found(self.fails()))
        c2 = self.commit(files={"tests/test_docs.py": list_file([WORD_B], exempt=EXEMPT_ALL),
                                "other/z.md": f"{WORD_B}\n"})
        lines = self.fails()
        self.assertIn(f"publish: {c2} other/z.md:{F_B}", lines, "a label HEAD adds counts too")
        self.assertIn(f"publish: {c2} tests/test_docs.py:{F_B}", lines)

    def test_head_exemptions_count_only_when_the_base_has_no_exemption_function(self):
        """User decision 2026-11-13: HEAD's forbidden_exempt answers only when the base has none; the exempted
        findings are counted per label number."""
        self.commit("list without exemptions", files={"tests/test_docs.py": list_file([WORD_A], exempt="")})
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        c = self.commit(files={"tests/test_docs.py": list_file([WORD_A]), "allowed/x.md": f"{WORD_A}\n",
                               "other/y.md": f"{WORD_A}\n"})
        lines = self.fails()
        self.assertEqual([f"publish: {c} other/y.md:{F_A}"], self.found(lines))
        self.assertIn(f"{NOTE}exempt {F_A} 1 by HEAD", lines)
        self.git("reset", "-q", "--hard", "origin/main")
        self.commit(files={"tests/test_docs.py": list_file([WORD_A]), "allowed/x.md": f"{WORD_A}\n"})
        self.assertEqual([f"{NOTE}exempt {F_A} 1 by HEAD", self.pass_line(1)], self.passes())

    def test_head_exemptions_are_ignored_when_the_base_has_the_function(self):
        c = self.commit(files={"tests/test_docs.py": list_file([WORD_A], exempt=EXEMPT_ALL),
                               "elsewhere/x.md": f"{WORD_A}\n"})
        self.assertEqual([f"publish: {c} elsewhere/x.md:{F_A}"], self.found(self.fails()))

    def test_without_a_base_list_the_head_exemptions_count(self):
        self.git("rm", "-q", "tests/test_docs.py")
        self.commit("no list")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.commit(files={"tests/test_docs.py": list_file(["nu" + "mbat"], exempt=EXEMPT_ALL),
                           "allowed/x.md": "nu" + "mbat\n"})
        lines = self.passes()
        self.assertIn(f"{NOTE}exempt {F_A} 2 by HEAD", lines)
        self.assertIn(f"{NOTE}the list tests/test_docs.py is not at the base", lines)
        self.assertEqual(self.pass_line(1, at="HEAD"), lines[-1])

    def test_a_list_neither_side_holds_exits_3(self):
        self.commit(files={"a.md": "clean\n"})
        lines = self.fails("--forbidden", "nothing/here.py", code=3)
        self.assertIn("nothing/here.py", lines[0])

    def test_a_head_list_runs_apart_from_the_checker(self):
        """HEAD's list file runs in its own process: it can add labels, not change how the checker judges."""
        meddle = "import subprocess\nsubprocess.run = None\nimport re as _r\n_r.compile = None\n"
        c = self.commit(files={"tests/test_docs.py": list_file([], extra=meddle), "a.md": f"{WORD_A}\n"})
        self.assertEqual([f"publish: {c} a.md:{F_A}"], self.fails())
        self.commit(files={"tests/test_docs.py": "import os\nos._exit(0)\n"})
        lines = self.fails(code=3)
        self.assertIn("HEAD:tests/test_docs.py", lines[0])

    def test_a_merge_counts_only_lines_new_to_every_parent(self):
        self.git("checkout", "-q", "-b", "side")
        side = self.commit(files={"side.md": f"{WORD_A} side\n"})
        self.git("checkout", "-q", "main")
        self.commit(files={"main.md": "clean\n"})
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        self.write("evil.md", f"{WORD_A} merge\n")
        self.write("side.md", f"{WORD_A} side\nmore\n")
        merge = self.commit("merge side")
        # side.md's first line came from the side commit (counted there); evil.md is new to both parents.
        self.assertEqual(sorted([f"publish: {side} side.md:{F_A}", f"publish: {merge} evil.md:{F_A}"]),
                         sorted(self.fails()))

    def test_odd_path_names(self):
        c = self.commit(files={"a b/ü x.md": f"{WORD_A}\n", 'say"hi.md': f"{WORD_A}\n",
                               "tab\tname.md": f"{WORD_A}\n"})
        self.assertEqual(sorted([f"publish: {c} a b/ü x.md:{F_A}", f'publish: {c} say"hi.md:{F_A}',
                                 f"publish: {c} tab\tname.md:{F_A}"]), sorted(self.fails()))

    def test_a_renamed_path_is_a_new_name(self):
        self.commit(files={"plain.md": "clean\nlines\n"})
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("mv", "plain.md", f"{WORD_A}.md")
        c = self.commit()
        self.assertEqual([f"publish: {c} path:{F_A}"], self.fails())


class TrackedPathTests(Case):
    def test_improve_paths_in_index_and_commit_trees(self):
        c = self.commit(files={".improve/engine/x.md": "note\n", ".claude/devenv.local.md": "x\n"})
        lines = self.fails()
        for path in (".improve/engine/x.md", ".claude/devenv.local.md"):
            self.assertIn(f"publish: {c} tracks {path}", lines)
            self.assertIn(f"publish: index tracks {path}", lines)
        self.git("rm", "-q", "--cached", "-r", ".improve", ".claude/devenv.local.md")
        self.assertEqual(sorted([f"publish: {c} tracks .improve/engine/x.md",
                                 f"publish: {c} tracks .claude/devenv.local.md"]), sorted(self.fails()))
        self.git("reset", "-q", "--hard", "origin/main")
        self.write(".improve/y.md", "note\n")
        self.git("add", "-f", ".improve/y.md")
        self.assertEqual(["publish: index tracks .improve/y.md"], self.fails())

    def test_engine_repo_detected(self):
        self.commit(files={".claude/reports/r.md": "report\n"})
        self.passes()
        self.commit(files={".claude-plugin/plugin.json": '{"name": "other"}\n', "baseline/manifest": "x\n"})
        self.passes()
        c = self.commit(files={".claude-plugin/plugin.json": '{"name": "devenv"}\n'})
        lines = self.fails()
        self.assertIn(f"publish: {c} tracks .claude/reports/r.md", lines)
        self.assertIn("publish: index tracks .claude/reports/r.md", lines)
        self.passes("--no-engine-repo")


class AuthorTests(Case):
    def test_author_email_must_match(self):
        a = self.commit(author=OTHER)
        b = self.commit(committer=OTHER)
        proc = self.run_check()
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([f"publish: {a} author som…", f"publish: {b} committer som…"], proc.stdout.splitlines())
        for address in (OTHER, GOOD):
            self.assertNotIn(address, proc.stdout + proc.stderr)
        self.assertEqual([f"{NOTE}base HEAD is not a remote ref", self.pass_line(0, base="HEAD")],
                         self.passes(email=GOOD, base="HEAD"))
        lines = self.fails(email=OTHER)
        self.assertEqual([f"publish: {a} committer kee…", f"publish: {b} author kee…"], lines)


class BinaryTests(Case):
    """A file git classifies as binary is still read line by line (`--text`)."""

    def test_a_nul_byte_does_not_hide_a_file(self):
        c = self.commit(files={"b.dat": f"{WORD_A}\n\0\n"})
        self.assertEqual([f"publish: {c} b.dat:{F_A}"], self.fails())

    def test_attributes_in_the_range_do_not_hide_a_file(self):
        c = self.commit(files={".gitattributes": "* -diff\n", "b.txt": f"{WORD_A}\n"})
        self.assertEqual([f"publish: {c} b.txt:{F_A}"], self.fails())

    def test_local_attributes_do_not_hide_a_file(self):
        info = self.top / ".git" / "info"
        info.mkdir(parents=True, exist_ok=True)
        with (info / "attributes").open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("* -diff\n")
        c = self.commit(files={"b.txt": f"{WORD_A}\n"})
        self.assertEqual([f"publish: {c} b.txt:{F_A}"], self.fails())

    def test_a_binary_file_new_in_a_merge_is_read(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit(files={"side.md": "clean\n"})
        self.git("checkout", "-q", "main")
        self.commit(files={"main.md": "clean\n"})
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        self.write("evil.bin", f"{WORD_A}\n\0\n")
        merge = self.commit("merge side")
        self.assertEqual([f"publish: {merge} evil.bin:{F_A}"], self.fails())


class OrderTests(Case):
    """The range is read in full before any list file runs, and no local replacement is followed."""

    def head_list(self, code):
        top = str(self.top)
        return list_file([], extra=f"import subprocess\nTOP = {top!r}\n{code}\n")

    def test_a_head_list_that_writes_local_attributes_is_too_late(self):
        code = ("from pathlib import Path\n"
                "with (Path(TOP) / '.git' / 'info' / 'attributes').open('w', encoding='utf-8', newline='\\n') as fh:\n"
                "    fh.write('* -diff\\n')")
        c = self.commit(files={"tests/test_docs.py": self.head_list(code), "b.txt": f"{WORD_A}\n"})
        self.assertEqual([f"publish: {c} b.txt:{F_A}"], self.fails())
        self.assertTrue((self.top / ".git" / "info" / "attributes").is_file(), "the list file did run")

    def test_a_head_list_that_moves_head_stops_the_check(self):
        code = "subprocess.run(['git', '-C', TOP, 'commit', '-q', '--allow-empty', '-m', 'late'], check=True)"
        self.commit(files={"tests/test_docs.py": self.head_list(code)})
        lines = self.fails(code=3)
        self.assertEqual(["publish: the repository changed while a list file ran"], lines)

    def test_replace_refs_and_grafts_are_not_followed(self):
        c1 = self.commit(files={"a.md": f"secret {WORD_A}\n"})
        clean = self.git("commit-tree", "origin/main^{tree}", "-p", "origin/main", "-m", "clean").stdout.strip()
        self.git("replace", c1, clean)
        self.assertEqual([f"publish: {c1} a.md:{F_A}"], self.fails())
        self.git("replace", "-d", c1)
        c2 = self.commit(files={"b.md": "clean\n"})
        with (self.top / ".git" / "info" / "grafts").open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.git("rev-parse", "HEAD").stdout.strip() + "\n")
        self.assertEqual([f"publish: {c1} a.md:{F_A}"], self.fails(), f"the graft hides {c1} behind {c2}")


class ReportTests(Case):
    def test_a_base_outside_refs_remotes_is_named(self):
        self.commit(files={"a.md": f"{WORD_A}\n"})
        lines = self.passes(base="HEAD")
        self.assertEqual([f"{NOTE}base HEAD is not a remote ref", self.pass_line(0, base="HEAD")], lines)

    def test_an_empty_list_exits_3(self):
        self.commit(files={"tests/test_docs.py": list_file([]), "a.md": f"{WORD_A}\n"})
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        lines = self.fails(code=3)
        self.assertEqual(["publish: the list tests/test_docs.py has no labels"], lines)
        self.commit(files={"other/empty.py": "FORBIDDEN = []\n"})
        self.assertEqual(["publish: the list other/empty.py has no labels"],
                         self.fails("--forbidden", "other/empty.py", code=3))

    def test_a_list_only_at_head_is_named(self):
        c = self.commit(files={"other/list.py": list_file([WORD_B], split=True), "b.md": f"{WORD_B}\n"})
        lines = self.fails("--forbidden", "other/list.py")
        self.assertIn(f"publish: {c} b.md:{F_A}", lines)
        self.assertIn(f"{NOTE}the list other/list.py is not at the base", lines)
        self.git("reset", "-q", "--hard", "origin/main")
        self.commit(files={"other/list.py": list_file([WORD_B], split=True)})
        self.assertEqual([f"{NOTE}the list other/list.py is not at the base",
                          self.pass_line(1, at="HEAD", rel="other/list.py")],
                         self.passes("--forbidden", "other/list.py"))

    def test_a_bare_repository_skips_the_index_only(self):
        c = self.commit(files={"a.md": f"{WORD_A}\n"})
        bare = self.tmp / "bare.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(self.top), str(bare)], check=True, capture_output=True,
                       env=self.env)
        base = self.git("rev-parse", "origin/main").stdout.strip()
        subprocess.run(["git", "-C", str(bare), "update-ref", "refs/remotes/origin/main", base], check=True,
                       env=self.env)
        lines = self.fails(cwd=bare)
        self.assertEqual([f"publish: {c} a.md:{F_A}"], self.found(lines))
        self.assertIn(f"{NOTE}bare repository: the index is not checked", lines)


class MaskTests(Case):
    def test_output_shows_no_word_label_path_or_address(self):
        c = self.commit(files={f"docs-{WORD_A}/n.md": f"{WORD_A}\n", f".improve/{WORD_A}.md": "note\n"},
                        author=SHORT_ADDRESS)
        lines = self.fails()
        self.assertIn(f"publish: {c} docs-***/n.md:{F_A}", lines)
        self.assertIn(f"publish: {c} path:{F_A}", lines)
        self.assertIn(f"publish: {c} tracks .improve/***.md", lines)
        self.assertIn("publish: index tracks .improve/***.md", lines)
        self.assertIn(f"publish: {c} author x…", lines, "a third of a short address at most")
        out = "\n".join(lines)
        for secret in (WORD_A, SHORT_ADDRESS, GOOD):
            self.assertNotIn(secret, out)

    def test_error_lines_carry_no_absolute_path(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        proc = self.run_check(cwd=outside)
        self.assertEqual(3, proc.returncode)
        proc2 = self.run_check("--forbidden", str(self.tmp / "elsewhere.py"))
        self.assertEqual(2, proc2.returncode)
        for out in (proc.stdout + proc.stderr, proc2.stdout + proc2.stderr):
            self.assertNotIn(str(self.tmp), out)


class NameTests(Case):
    def test_author_and_committer_names_are_scanned(self):
        a = self.commit(author_name=f"Dev {WORD_A}")
        b = self.commit(committer_name=f"{WORD_A} Dev")
        self.assertEqual([f"publish: {a} author-name:{F_A}", f"publish: {b} committer-name:{F_A}"], self.fails())

    def test_the_first_address_of_a_person_line_counts(self):
        """git reads the address between the first `<` and the next `>`; so does the check."""
        tree = self.git("rev-parse", "origin/main^{tree}").stdout.strip()
        parent = self.git("rev-parse", "origin/main").stdout.strip()
        raw = (f"tree {tree}\nparent {parent}\nauthor Dev <{OTHER}> x <{GOOD}> 1700000000 +0000\n"
               f"committer Dev <{GOOD}> 1700000000 +0000\n\ntwo addresses\n")
        sha = subprocess.run(["git", "-C", str(self.top), "hash-object", "-t", "commit", "-w", "--literally", "--stdin"],
                             input=raw, capture_output=True, text=True, encoding="utf-8", check=True,
                             env=self.env).stdout.strip()
        self.git("update-ref", "HEAD", sha)
        self.assertEqual(OTHER, self.git("log", "-1", "--format=%ae").stdout.strip())
        self.assertEqual([f"publish: {sha[:7]} author som…"], self.fails())


class TagTests(Case):
    def tag(self, name, message, tagger=GOOD, tagger_name="Dev", rev="HEAD"):
        env = dict(self.env, GIT_COMMITTER_EMAIL=tagger, GIT_COMMITTER_NAME=tagger_name)
        self.git("tag", "-a", name, "-m", message, rev, env=env)

    def test_annotated_tag_tagger_and_message(self):
        self.commit(files={"a.md": "clean\n"})
        self.tag("v1", f"release {WORD_A}", tagger=OTHER)
        self.git("tag", "light")
        self.assertEqual(["publish: tag v1 tagger som…", f"publish: tag v1 message:{F_A}"], self.fails())

    def test_every_tag_is_read_not_only_the_range(self):
        self.tag(f"old-{WORD_A}", "old", tagger_name=f"Dev {WORD_A}", rev="origin/main")
        self.git("tag", f"lw-{WORD_A}", "origin/main")
        lines = self.fails()
        self.assertEqual(sorted(["publish: tag lw-*** name:F01", "publish: tag old-*** name:F01",
                                 "publish: tag old-*** tagger-name:F01"]), sorted(lines))


class CodeConditionTests(unittest.TestCase):
    def test_cross_platform_conditions(self):
        path = ROOT / "tests" / "test_crossplatform.py"
        spec = importlib.util.spec_from_file_location("crossplatform_for_publish", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual([], module.scan(SCRIPT.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
