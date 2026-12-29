"""Tests for `cross_verify_run.py judge <order file>`: it prepares the second judgment of a unit from its order, searches
every byte it would send, and calls the outside review tool only when nothing was found.

Every case builds a git repository (integration branch `main`, an ignored `.improve` with an `engine` area, a worktree
on `fix/demo`) whose second-judgment lane is the outside review tool, and runs a copy of scripts/ whose quota script is
the fake of test_cross_verify_run.py; the tool is that file's fake too, so nothing is ever called for real. HOME is a
temporary folder, and the git name and mail of the repository are made up."""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


XT = load(ROOT / "tests" / "test_cross_verify_run.py", "judge_prep_runner_fakes")  # the fake tool and quota script
RR = load(ROOT / "scripts" / "review_rounds.py", "judge_prep_review_rounds")  # the key and verdict names it takes
XV = load(ROOT / "scripts" / "cross_verify_run.py", "judge_prep_runner")  # the ledger reader and writer
CH = load(ROOT / "scripts" / "check_handoff.py", "judge_prep_check_handoff")  # the secret forms
TOOL = XT.TOOL
MODEL = "test-model-1"
WHO, MAIL = "Zephyr Quill", "zephyr@example.invalid"
TOKEN = "gh" + "p_" + "A1b2" * 10
RESULT = XT.RESULT_RE
TREE = None  # the copy of scripts/ and baseline/ every case runs, made once


def setUpModule():
    global TREE
    TREE = Path(tempfile.mkdtemp(prefix="judge-prep-tree-")).resolve()
    for name in ("scripts", "baseline"):
        shutil.copytree(ROOT / name, TREE / name, ignore=shutil.ignore_patterns("__pycache__"))
    (TREE / "baseline" / "files" / "scripts" / (TOOL + "_quota.py")).write_text(XT.FAKE_QUOTA, encoding="utf-8")


def tearDownModule():
    shutil.rmtree(TREE, ignore_errors=True)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


ORDER = """# 발주: {name}

영역: engine · 등급: ④ · 단계: 구현
목표: the tool answers two where it answered one. 조항: C-1
등급 사유: a gate
역할: worker-a · opus · high
쓰기 목록: {write}
작업 트리: {tree}
선행: 없음

## 종결 조건

- C1 · run: `git -C ../wt status --porcelain` → 0줄
"""
WRITE = "(worktree `../wt` 안) `scripts/a.py` · 브랜치 `fix/demo`(커밋 1개) ; (엔진 저장소 안) `.improve/engine/{name}-return.md`"
ASK = """# Ask

## Purpose
The tool answers two where it answered one.

## Decided limits
- The help text is not part of this unit.

## Questions
{own}
"""


def answer(h=(), questions=("Q1 · none", "Q2 · none", "Q3 · none", "Q4 · none")):
    """A stage 1 answer: a finding line per item of `h`, then the question lines, then the end line the tool asks for."""
    lines = ["needs changes" if h else "pass", f"H {len(h)} · M 0 · L 0"]
    lines += [f"H{n} · {text}" for n, text in enumerate(h, 1)]
    return "\n".join([*lines, *questions]) + "\n{END}\n"


FINDING = "scripts/a.py:1 · class: stall · origin: README.md:1 · `a` -> base: 1, tip: hangs · end the loop (read)"


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="judge-prep-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.user("provider: " + TOOL)
        self.top = self.tmp / "proj"
        self.top.mkdir()
        git(self.top, "init", "-q", "-b", "main")
        git(self.top, "config", "user.name", WHO)
        git(self.top, "config", "user.email", MAIL)
        self.put(self.top, ".gitignore", "/.improve/\n/.claude/devenv.local.md\n")
        self.lane("cross-" + "critic")
        self.put(self.top, "scripts/a.py", "print(1)\n")
        self.put(self.top, "scripts/gone.py", "print('gone')\n")
        self.put(self.top, "tests/test_a.py", "import unittest\n")
        self.put(self.top, "docs/a.md", "It answers one.\n")
        self.save(self.top, "base")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.xv = self.area / ".xv"
        self.state = self.top / ".improve" / "state"
        (self.state / "dispatch-seal").mkdir(parents=True)
        self.wt = self.tmp / "wt"
        git(self.top, "worktree", "add", "-q", "-b", "fix/demo", str(self.wt))
        self.order()
        self.ask()
        self.bin, self.fake = self.tmp / "bin", self.tmp / "fake"
        self.bin.mkdir()
        XT.write(self.bin / TOOL, f"#!{sys.executable}\nTOOL = {TOOL!r}\n" + XT.FAKE_TOOL)
        (self.bin / TOOL).chmod(0o755)
        (self.fake / "calls").mkdir(parents=True)
        (self.fake / "pids").mkdir()
        self.scenario(answer())

    # --- the project --------------------------------------------------------------------------------------
    def put(self, tree, rel, text):
        path = Path(tree) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def save(self, tree, message):
        git(tree, "add", "-A")
        git(tree, "commit", "-q", "--no-verify", "-m", message)
        return git(tree, "rev-parse", "HEAD")

    def user(self, *choice, rounds=3):
        """The user layer: the choice of the outside tool and the cap of the rounds."""
        lines = ["## cross-critic", *choice]
        if choice and choice[0] != "provider: none":
            lines += [f"model: {MODEL}", "effort: high"]
        if choice and choice[0].endswith(TOOL):
            lines.append("fallback-model: none")
        self.put(self.home, ".claude/devenv.local.md", "\n".join([*lines, "", "## review-rounds", f"rounds: {rounds}", ""]))

    def lane(self, name):
        self.put(self.top, ".claude/devenv.local.md",
                 f"## paths\nrecords_root: .improve\n\n## second-judgment\nlane: {name}\n")

    def order(self, name="demo", write=WRITE, tree="`../wt`"):
        path = self.put(self.area, f"{name}-order.md", ORDER.format(name=name, write=write.format(name=name), tree=tree))
        head = git(self.top, "rev-parse", "HEAD")
        self.put(self.state, f"dispatch-seal/{name}.json", json.dumps(
            {"area": str(self.area), "entries": [{"made": "2026-01-01T00:00:00Z", "made_ns": 1, "reason": None,
                                                  "trees": {".": {"path": str(self.top), "head": head}}}]}))
        return path

    def ask(self, text=ASK, own="- none", name="demo"):
        return self.put(self.xv, f"{name}-judge-ask.md", text.replace("{own}", own))

    def change(self, text="print(2)\n", rel="scripts/a.py", message="work"):
        """One commit of the unit in its worktree."""
        self.put(self.wt, rel, text)
        return self.save(self.wt, message)

    def rows(self, *rows):
        """The round ledger's rows, each (key, round, h, sha256)."""
        text = "".join("\t".join((key, str(rnd), str(h), "0", "0", digest, "2026-01-01T00:00:00Z",
                                  f"review-archive/{key}-r{rnd}.md")) + "\n" for key, rnd, h, digest in rows)
        self.put(self.state, "review-rounds.tsv", text)

    # --- the fake tool ------------------------------------------------------------------------------------
    def scenario(self, *texts):
        """The answers of the next calls; an item that is no text is a whole scenario of the fake."""
        XT.write(self.fake / "scenarios.json", json.dumps(
            [XT.completed(answer=t) if isinstance(t, str) else t for t in texts]))

    def called(self):
        return XT.read_number(self.fake / "count") or 0

    def sent(self, n=1):
        """{name: sha256} of the work folder the fake saw at its call n."""
        return dict(json.loads((self.fake / "calls" / f"{n}.json").read_text(encoding="utf-8"))["files"])

    def argv(self, n=1):
        return json.loads((self.fake / "calls" / f"{n}.json").read_text(encoding="utf-8"))["argv"]

    def files(self, stem="demo-judge"):
        """{name: bytes} of the snapshot the last stage-open line names."""
        return {e["name"]: Path(e["source"]).read_bytes() for e in self.ledger(stem, "stage-open")[-1]["work_files"]}

    def brief(self, stem="demo-judge"):
        return self.files(stem)[f"{stem}-xv-brief.md"].decode("utf-8")

    def ledger(self, stem="demo-judge", kind=None):
        return [r for r in XV.ledger_read(self.xv, stem) if kind in (None, r["kind"])]

    # --- running ------------------------------------------------------------------------------------------
    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CLAUDE"))}
        env.update(HOME=str(self.home), XVRUN_FAKE_DIR=str(self.fake), DEVENV_USAGE_LOG="off", SHELL="/bin/sh",
                   PATH=str(self.bin) + os.pathsep + os.environ["PATH"], PYTHONDONTWRITEBYTECODE="1",
                   GIT_CONFIG_NOSYSTEM="1", **extra)
        return env

    def judge(self, *args, order=None, patch=None, times=("--deadline-seconds", "20", "--retry-delays", "0,0")):
        """`judge` as a process; `patch` is code that changes the runner's module `m` before it runs."""
        script = TREE / "scripts" / "cross_verify_run.py"
        argv = ["judge", str(order or self.area / "demo-order.md"), *args, *times]
        start = [sys.executable, str(script)] if patch is None else [sys.executable, "-c", (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('m', {str(script)!r})\n"
            "m = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\n" + patch
            + "\nsys.exit(m.main(sys.argv[1:]))\n")]
        return subprocess.run([*start, *argv], capture_output=True, text=True, encoding="utf-8", env=self.env(),
                              cwd=str(self.top), timeout=120)

    def result(self, proc):
        """The fields of the result line, which is the last line."""
        lines = proc.stdout.splitlines()
        self.assertTrue(lines, proc.stderr)
        self.assertRegex(lines[-1], RESULT, proc.stdout + proc.stderr)
        self.assertEqual(1, sum(bool(RESULT.match(ln)) for ln in lines), proc.stdout)
        return dict(part.split("=", 1) for part in lines[-1].split(" "))

    def next_line(self, proc):
        """The one `next:` line, which stands right before the result line."""
        lines = proc.stdout.splitlines()
        self.assertEqual(1, sum(ln.startswith("next: ") for ln in lines), proc.stdout + proc.stderr)
        self.assertTrue(lines[-2].startswith("next: "), proc.stdout)
        return lines[-2]

    def done(self, proc, calls=1):
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("completed", self.result(proc)["outcome"], proc.stdout + proc.stderr)
        self.assertEqual(calls, self.called())
        return self.next_line(proc)

    def refused(self, proc, *needles, calls=0):
        """Exit 2, no call, the reason on stderr and the next step on stdout; returns both."""
        text = proc.stdout + proc.stderr
        self.assertEqual(2, proc.returncode, text)
        self.assertEqual(calls, self.called(), text)
        self.assertNotEqual("completed", self.result(proc)["outcome"])
        self.assertIn("judge: ", proc.stderr)
        for needle in needles:
            self.assertIn(needle, text)
        return self.next_line(proc)

    def record(self, line):
        """Run the `review record` command of a `next:` line with the scripts of the copy."""
        words = re.search(r"`<python> \S+ (review record .+)`", line).group(1).split(" ")
        proc = subprocess.run([sys.executable, str(TREE / "scripts" / "review_rounds.py"), *words[1:]],
                              capture_output=True, text=True, encoding="utf-8", env=self.env(), cwd=str(self.top),
                              timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout

    def first_round(self, *h):
        """The unit's first commit judged and recorded; the commit."""
        tip = self.change()
        self.scenario(answer(h))
        self.record(self.done(self.judge()))
        return tip


class RefusalTests(Case):
    """B1 to B8: nothing is sent, and the reason and the next step are said."""

    def test_b1_a_trace_in_the_ask_file(self):
        self.change()
        for kind, text in (("home folder path", f"see {self.home}/notes"), ("git user name", f"by {WHO}."),
                           ("git user email", f"mail {MAIL}")):
            with self.subTest(kind=kind):
                self.ask(ASK.replace("The help text", text + " the help text"))
                proc = self.judge()
                self.assertIn("demo-judge-ask.md", self.refused(proc, kind))
                self.assertNotIn(text, proc.stdout + proc.stderr)
                self.assertFalse((self.xv / "demo-judge-files").exists())
                self.assertEqual([], self.ledger())

    def test_b2_a_token_or_a_nul_in_a_changed_file(self):
        for kind, data in (("GitHub token", f"KEY = '{TOKEN}'\n"), ("not text", b"a = 1\0\n"),
                           ("not text", b"a = '\xff\xfe'\n")):
            with self.subTest(kind=kind, data=data):
                self.change(data)
                proc = self.judge()
                self.assertIn("--leave-out=scripts/a.py", self.refused(proc, "scripts/a.py", kind))
                self.assertNotIn(TOKEN, proc.stdout + proc.stderr)

    def test_b2_a_token_only_the_patch_holds(self):
        self.put(self.top, "docs/a.md", f"old {TOKEN}\n")
        self.save(self.top, "a token in the base")
        git(self.wt, "merge", "-q", "--ff-only", "main")
        self.change("clean\n", "docs/a.md")
        self.assertIn("--leave-out=docs/a.md", self.refused(self.judge(), "docs/a.md", "GitHub token"))

    def test_b2_a_secret_at_the_head_of_a_removed_line(self):
        """A patch puts one character before each line, so a form that asks what stands left of it is searched without
        that character too; every form of SECRET_PATTERNS has a sample here."""
        forms = {"GitHub token": TOKEN, "GitHub fine-grained token": "github" + "_pat_" + "A1b2" * 6,
                 "sk- API key": "sk" + "-" + "Ab1" * 8, "Slack token": "xox" + "b-" + "1a2b3c" * 3,
                 "AWS access key": "AK" + "IA" + "A1" * 8, "Google API key": "AI" + "za" + "Ab1-_" * 7}
        self.assertEqual({kind for kind, _ in CH.SECRET_PATTERNS}, set(forms))
        for kind, rx in CH.SECRET_PATTERNS:
            self.assertRegex(forms[kind], rx)
        texts = [(kind, f"{value}\n") for kind, value in forms.items()]
        texts += [(CH.KEY_KIND, ("Ab1/" * 16 + "\n") * 6), (CH.KEY_KIND, ("+b1/" * 16 + "\n") * 6),
                  ("sk- API key", f"-{forms['sk- API key']}\n")]  # the last one: a patch that is a file of the unit
        for n, (_, text) in enumerate(texts):
            self.put(self.top, f"docs/only{n}.txt", text)
            self.put(self.top, f"docs/some{n}.txt", f"first\n{text}last\n")
        base = self.save(self.top, "secrets in the base")
        for n, (kind, _) in enumerate(texts):
            for name, left in ((f"docs/only{n}.txt", None), (f"docs/some{n}.txt", "first\nlast\n")):
                with self.subTest(kind=kind, name=name):
                    git(self.wt, "reset", "-q", "--hard", base)
                    if left is None:
                        git(self.wt, "rm", "-q", name)
                    else:
                        self.put(self.wt, name, left)
                    self.save(self.wt, "the secret removed")
                    self.assertIn(f"--leave-out={name}", self.refused(self.judge("--dry-run"), f"{name}: {kind}"))

    def test_b2_a_secret_in_a_patch_that_a_document_holds(self):
        """An indented patch, a quoted one and the two marks of a merge commit's: any run of marks before the secret."""
        key, body = "sk" + "-" + "Ab1" * 8, ["+b1/" * 16] * 3  # a body whose own first character is a mark
        for kind, lines in (("sk- API key", [key]), (CH.KEY_KIND, body)):
            for head in ("    -", "> -", "--"):
                with self.subTest(kind=kind, head=head):
                    self.change("".join(f"{head}{line}\n" for line in lines), "docs/a.md")
                    self.assertIn("--leave-out=docs/a.md",
                                  self.refused(self.judge("--dry-run"), f"docs/a.md: {kind}"))
        self.refused(self.judge())

    def test_b1_a_folder_name_made_of_the_home_path_at_the_head_of_a_line(self):
        """Its own first character is a mark, so only the text as it is holds it."""
        self.change(str(self.home).replace("/", "-") + "/x\n", "docs/a.md")
        self.refused(self.judge(), "docs/a.md: home folder path")

    def test_b1_the_home_folder_in_a_tools_folder_name_and_the_traces_in_another_case(self):
        slug = str(self.home).replace("/", "-")
        for kind, text in (("home folder path", f"projects/{slug}-proj/x"), ("home folder path", slug.swapcase()),
                           ("home folder path", f"{str(self.home).swapcase()}/work"),
                           ("git user name", f"by {WHO.lower()}."), ("git user name", f"by {WHO.upper()}.")):
            with self.subTest(text=text):
                self.change(f"print(2)  # {text}\n")
                self.refused(self.judge("--dry-run"), f"scripts/a.py: {kind}")

    def test_what_stands_before_a_secret_in_its_line_does_not_hide_it(self):
        """The table of the search: form of the secret, mark of the patch, what the line holds before the secret."""
        whole = ["Ab1/" * 16] * 6
        forms = {"sk": ["sk" + "-" + "Ab1" * 8], "token": [TOKEN], "body": whole, "body from +": ["+b1/" * 16] * 6,
                 "body from /": ["/b1+" * 16] * 6, "body with CR": [line + "\r" for line in whole],
                 "block": ["-----BEGIN " + "PRIVATE KEY-----", *whole, "-----END " + "PRIVATE KEY-----"]}
        before = ("", "-", "+", " ", "\t", "\t\t", "    ", "\t-", "    -", "--", "+\t+", "> ", "> -", ">> ", "* ", "| ", "# ",
                  "// ", '"', "`")
        missed = []
        for form, lines in forms.items():
            for mark in ("", "-", "+", " "):
                for head in before:
                    text = "@@ -1 +1 @@\n" + "".join(f"{mark}{head}{line}\n" for line in lines)
                    if not any(CH.key_blocks(t.split("\n")) or any(rx.search(t) for _, rx in CH.SECRET_PATTERNS)
                               for t in XV.readings(text)):
                        missed.append((form, mark, head))
        self.assertEqual([], missed)

    def test_file_names_that_look_like_arguments_are_sent(self):
        self.put(self.wt, "scripts/a=b.py", "print('b')\n")
        self.put(self.wt, "-demo.py", "print('c')\n")
        self.put(self.wt, "-key.py", f"KEY = '{TOKEN}'\n")
        self.save(self.wt, "work")
        self.assertIn("--leave-out=-key.py", self.refused(self.judge("--dry-run"), "-key.py: GitHub token"))
        self.done(self.judge("--leave-out=-key.py", "--also", "docs/a.md"))
        self.assertEqual({"demo-judge-xv-brief.md", "demo-judge-diff.patch", "scripts/a=b.py", "-demo.py", "docs/a.md"},
                         set(self.sent()))

    def test_more_than_three_own_questions(self):
        self.change()
        self.ask(own="\n".join(f"- Is part {n} right?" for n in range(4)))
        self.assertIn("demo-judge-ask.md", self.refused(self.judge(), "4 questions", "three"))
        self.ask(own="\n".join(f"- Is part {n} right,\n  and why?" for n in range(3)))
        proc = self.judge("--dry-run")
        self.done(proc, calls=0)
        self.assertIn("\nQ7. Is part 2 right, and why?\n", proc.stdout)

    def test_a_change_of_the_records_only(self):
        self.put(self.wt, ".gitignore", "/.claude/devenv.local.md\n")
        self.save(self.wt, "the records are tracked")
        git(self.top, "merge", "-q", "--ff-only", "fix/demo")
        self.put(self.wt, ".improve/engine/note.md", "a record\n")
        self.save(self.wt, "a record")
        self.refused(self.judge(), "changed nothing", "records", ".improve/")

    def test_b3_a_git_setting_that_cannot_be_read(self):
        self.change()
        real = shutil.which("git")
        XT.write(self.bin / "git", f"#!/bin/sh\ncase \"$*\" in *user.name*) exit 128;; esac\nexec '{real}' \"$@\"\n")
        (self.bin / "git").chmod(0o755)
        self.refused(self.judge(), "user.name", "cannot be read")

    def test_b4_no_quota_left_or_a_quota_that_cannot_be_read(self):
        self.change()
        XT.write(self.fake / "quota.json", json.dumps({"reason": "exhausted", "resets_at": 1893456000}))
        proc = self.judge()
        self.refused(proc, "quota", XV.reset_text(1893456000))
        self.assertEqual(("quota", "exhausted"), tuple(self.result(proc)[k] for k in ("outcome", "reason")))
        XT.write(self.fake / "quota.json", json.dumps({"reason": "no-response", "resets_at": None}))
        self.refused(self.judge(), "quota", "no-response")
        self.assertEqual([], self.ledger())

    def test_b6_a_round_that_is_not_the_next_one(self):
        self.change()
        self.assertIn("--round 1", self.refused(self.judge("--round", "2"), "round 1"))
        self.assertEqual([], self.ledger())

    def test_b6_a_first_round_asked_for_again(self):
        self.first_round(FINDING)
        self.change("print(3)\n")
        self.assertIn("--round 2", self.refused(self.judge("--round", "1"), "round 2", calls=1))

    def test_b7_uncommitted_empty_or_another_lane(self):
        self.refused(self.judge(), "changed nothing")
        self.change()
        self.put(self.wt, "scripts/a.py", "print(3)\n")
        self.refused(self.judge(), "not committed", "scripts/a.py")
        git(self.wt, "checkout", "-q", "--", ".")
        self.put(self.wt, "scripts/new.py", "print(3)\n")
        self.refused(self.judge(), "not committed", "scripts/new.py")
        (self.wt / "scripts" / "new.py").unlink()
        self.lane("judge-med")
        self.assertIn("--role judge", self.refused(self.judge(), "judge-med"))
        self.lane("cross-" + "critic")
        self.done(self.judge())

    def test_b7_the_users_choice_is_not_the_outside_tool(self):
        self.change()
        self.user("provider: none")
        self.refused(self.judge(), "provider=none")
        self.user("provider: claude")
        self.refused(self.judge(), "provider=claude")
        self.user()
        self.refused(self.judge("--model", "m", "--effort", "high"), "ask the user")

    def test_b7_an_order_without_a_seal(self):
        self.change()
        (self.state / "dispatch-seal" / "demo.json").unlink()
        self.assertIn("dispatch order", self.refused(self.judge(), "seal"))

    def test_b7_two_trees_of_one_unit(self):
        self.change()
        self.order(write=WRITE.replace("(엔진 저장소 안) ", "(엔진 저장소 안) `docs/a.md` · "))
        self.done(self.judge("--dry-run"), calls=0)
        self.put(self.top, "docs/a.md", "changed beside\n")
        self.save(self.top, "beside")
        line = self.refused(self.judge(), "two trees")
        for word in ("start", "open", "call", "--name demo-judge", str(self.xv)):
            self.assertIn(word, line)

    def test_b7_a_second_tree_counts_by_what_is_no_record(self):
        self.put(self.top, ".gitignore", "/.claude/devenv.local.md\n")
        self.save(self.top, "the records are not ignored")
        git(self.wt, "merge", "-q", "--ff-only", "main")
        two = self.tmp / "wt2"
        git(self.top, "worktree", "add", "-q", "-b", "fix/two", str(two))
        self.order(write=WRITE + " ; (worktree `../wt2` 안) `scripts/gone.py`")
        self.change()
        self.put(two, ".improve/engine/note.md", "a record\n")
        self.done(self.judge("--dry-run"), calls=0)
        self.put(two, "scripts/gone.py", "print('changed')\n")
        self.refused(self.judge("--dry-run"), "two trees")

    def test_b7_a_diff_of_the_repository_itself_that_fails(self):
        self.change()
        self.order(write=WRITE.replace("(엔진 저장소 안) ", "(엔진 저장소 안) `docs/a.md` · "))
        real = shutil.which("git")
        XT.write(self.bin / "git", f"#!/bin/sh\ncase \"$*\" in *'(literal)docs/a.md'*) exit 128;; esac\nexec '{real}' \"$@\"\n")
        (self.bin / "git").chmod(0o755)
        self.refused(self.judge("--dry-run"), "docs/a.md", "cannot be read from git")

    def test_b8_no_ask_file_then_an_unfilled_one(self):
        self.change()
        (self.xv / "demo-judge-ask.md").unlink()
        self.assertIn("without --dry-run", self.refused(self.judge("--dry-run"), "demo-judge-ask.md"))
        self.assertFalse((self.xv / "demo-judge-ask.md").exists())
        self.assertIn("demo-judge-ask.md", self.refused(self.judge(), "demo-judge-ask.md"))
        text = (self.xv / "demo-judge-ask.md").read_text(encoding="utf-8")
        self.assertIn("the tool answers two where it answered one", text)
        self.assertNotIn("C-1", text)
        self.refused(self.judge(), "not filled in")
        self.assertEqual(text, (self.xv / "demo-judge-ask.md").read_text(encoding="utf-8"))
        self.ask(ASK.replace("- The help text is not part of this unit.", "<<limits>>"))
        self.refused(self.judge(), "<<limits>>")
        self.ask(ASK.replace("- The help text is not part of this unit.", ""))
        self.refused(self.judge(), "Decided limits")
        self.ask(ASK.replace("The help text", "A line `<<title>>` in backticks and the help text"))
        self.done(self.judge())

    def test_a_round_the_ledger_would_not_take(self):
        self.user("provider: " + TOOL, rounds=1)
        self.first_round()  # H 0 at the cap
        self.change("print(3)\n")
        self.refused(self.judge(), "used its 1 review round", calls=1)

    def test_a_unit_that_needs_a_structure_review(self):
        self.change()
        self.rows(*(("demo", n, 1, sha(bytes([n]))) for n in (1, 2, 3)))
        self.refused(self.judge(), "structure review")

    def test_files_that_changed_between_the_search_and_the_call(self):
        self.change()
        proc = self.judge(patch="real = m.Judge.write_files\n"
                                "def late(self):\n"
                                "    files = real(self)\n"
                                "    for entry in files:\n"
                                "        if entry['name'].endswith('a.py'):\n"
                                "            open(entry['source'], 'ab').write(b'# later\\n')\n"
                                "    return files\n"
                                "m.Judge.write_files = late")
        self.assertEqual(0, self.called(), proc.stdout + proc.stderr)
        self.assertEqual("source-changed", self.result(proc)["reason"])
        self.next_line(proc)

    def test_an_open_of_another_process_does_not_change_the_attempt(self):
        """The attempt runs on the stage-open line judge wrote, whatever is opened under the name before the call."""
        self.change()
        other = self.put(self.tmp, "other.md", "another brief\n")
        entry = {"name": "demo-judge-xv-brief.md", "source": str(other), "sha256": sha(other.read_bytes())}
        line = {"kind": "stage-open", "stage": "S1", "lane": TOOL, "work_files": [entry],
                "work_folder": str(Path(tempfile.gettempdir()).resolve() / f"judge-prep-other-{os.getpid()}"),
                "input_sha256": {"worklist": XV.worklist_hash([(entry["name"], entry["sha256"])])}}
        proc = self.judge(patch=f"real = m.Call.settle\n"
                                f"def late(self, *args):\n"
                                f"    m.ledger_append(self.area, self.stem, {line!r})\n"
                                f"    return real(self, *args)\n"
                                f"m.Call.settle = late")
        self.done(proc)
        self.assertIn("scripts/a.py", self.sent())
        self.assertIn("review record", self.next_line(self.judge()))

    def test_also_takes_a_file_of_the_tip_commit_only(self):
        self.change()
        self.put(self.top, ".improve/engine/secret.txt", "x")
        self.put(self.wt, ".improve/note.txt", "x")  # there, ignored, and in no commit
        for value in (".improve/note.txt", "../proj/.improve/engine/secret.txt", str(self.wt / "docs/a.md"), "docs",
                      "docs/none.md"):
            with self.subTest(value=value):
                self.refused(self.judge("--also", value), "--also", value)
        self.put(self.top, "docs/b.md", f"{MAIL}\n")
        self.save(self.top, "a mail in a file of the base")
        git(self.wt, "merge", "-q", "--no-edit", "main")
        self.refused(self.judge("--also", "docs/b.md"), "docs/b.md", "git user email")
        self.done(self.judge("--also", "docs/a.md"))
        self.assertEqual(sha((self.wt / "docs/a.md").read_bytes()), self.sent()["docs/a.md"])

    def test_leave_out_takes_a_changed_file_only(self):
        self.change()
        self.refused(self.judge("--leave-out", "scripts/b.py"), "--leave-out", "scripts/b.py")
        self.refused(self.judge("--leave-out", "scripts/a.py"), "nothing is left")

    def test_a_wrong_command_line(self):
        for args in (("another.md",), ("--stage", "1"), ("--round", "x"), ("--model", "a b")):
            with self.subTest(args=args):
                proc = self.judge(*args, times=())
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual("user-action", self.result(proc)["outcome"])
                self.assertEqual(0, self.called())


class SendTests(Case):
    """P1 to P6, and what is said when an answer is there."""

    def test_p1_what_was_searched_is_what_is_sent(self):
        self.put(self.wt, "scripts/a.py", "print(2)\n")
        self.put(self.wt, "scripts/b.py", "print('b')\n")
        self.put(self.wt, "tests/test_a.py", "import unittest  # more\n")
        self.put(self.wt, "docs/a.md", "It answers two.\n")
        tip = self.save(self.wt, "work")
        base = git(self.top, "rev-parse", "HEAD")
        line = self.done(self.judge())
        names = {"demo-judge-xv-brief.md", "demo-judge-diff.patch", "scripts/a.py", "scripts/b.py", "tests/test_a.py"}
        files = self.files()
        self.assertEqual(names, set(files))
        self.assertEqual({n: sha(d) for n, d in files.items()}, self.sent())
        self.assertEqual(subprocess.run(["git", "-C", str(self.wt), "diff", base, tip], capture_output=True,
                                        check=True).stdout, files["demo-judge-diff.patch"])
        self.assertEqual(b"print(2)\n", files["scripts/a.py"])
        self.assertIn(MODEL, self.argv())
        self.assertIn("model_reasoning_effort=high", self.argv())
        brief = self.brief()
        for part in ("The tool answers two where it answered one.", "The help text is not part of this unit.",
                     "docs/a.md", base[:12], tip[:12], "\nQ4. "):
            self.assertIn(part, brief)
        self.assertNotIn("\nQ5. ", brief)
        (opened,) = self.ledger(kind="stage-open")
        self.assertEqual((base, tip, ["Q1", "Q2", "Q3", "Q4"]), tuple(opened[k] for k in ("base", "tip", "asked")))
        kinds = [r["kind"] for r in self.ledger()]
        self.assertEqual(["run-start", "stage-open", "attempt-start", "attempt-end"], kinds)
        self.assertIn(f"review record {self.top} {self.area / 'demo-judge-verdict.md'}", line)
        self.assertIn("recorded: demo-judge round 1: H 0", self.record(line))

    def test_the_answer_place_and_the_order_of_the_last_lines(self):
        self.change()
        proc = self.judge()
        self.done(proc)
        self.assertIn(f"answer: {self.xv / ('demo-judge-xv-' + TOOL + '-1.md')}", proc.stdout.splitlines())
        self.assertFalse((self.area / "demo-judge-verdict.md").exists())
        found = self.result(proc)
        self.assertEqual(("completed", "ok", "1", "a1", "none"),
                         tuple(found[k] for k in ("outcome", "reason", "stage", "attempt", "next")))

    def test_the_arguments_win_over_the_users_choice(self):
        self.change()
        self.done(self.judge("--model", "other-model", "--effort", "max"))
        self.assertIn("other-model", self.argv())
        self.assertIn("model_reasoning_effort=max", self.argv())

    def on_disk(self):
        """{path: (time of the last write, bytes)} of every file of the project and its worktree, git's own too. git sets
        the time of an object it would write and finds there, so an object counts by its bytes."""
        return {str(p): ("objects" in p.parts or p.stat().st_mtime_ns, p.read_bytes()) for top in (self.top, self.wt) for p in top.rglob("*")
                if p.is_file()}

    def test_dry_run_shows_what_would_be_sent_and_calls_nothing(self):
        self.change()
        proc = self.judge("--dry-run")
        self.done(proc, calls=0)
        self.assertRegex(proc.stdout, rf"(?m)^sends to {TOOL}: demo-judge: 3 files, [0-9]+ bytes")
        self.assertIn("\n- scripts/a.py (9 bytes)\n", proc.stdout)
        self.assertIn("\n# Second judgment brief demo-judge\n", proc.stdout)
        self.assertEqual([], self.ledger())

    def test_dry_run_writes_nothing(self):
        """Not even in a round whose fix patch git has to merge for, nor where an attempt of the name failed before."""
        self.first_round(FINDING)
        self.put(self.top, "scripts/other.py", "print('other unit')\n")
        self.save(self.top, "another unit")
        git(self.wt, "merge", "-q", "--no-edit", "main")
        self.change("print(3)\n")
        self.scenario(XT.unauthorized())
        self.judge()
        self.change("print(4)\n")
        before = self.on_disk()
        self.done(self.judge("--dry-run"), calls=2)
        self.assertEqual(before, self.on_disk())

    def test_an_earlier_attempt_keeps_its_files(self):
        self.change()
        self.scenario(XT.unauthorized(), answer())
        self.judge()
        first = self.files()
        sources = [Path(e["source"]) for e in self.ledger(kind="stage-open")[0]["work_files"]]
        self.change("print(3)\n")
        self.done(self.judge(), calls=2)
        self.assertEqual(sorted(first.values()), sorted(p.read_bytes() for p in sources))
        self.assertEqual(b"print(3)\n", self.files()["scripts/a.py"])

    def test_the_same_attempt_again_leaves_its_files_alone(self):
        """A copy that is there and whole is used as it is; one that is not is replaced."""
        self.change()
        self.scenario(XT.unauthorized(), XT.unauthorized(), answer())
        self.judge()
        sources = [Path(e["source"]) for e in self.ledger(kind="stage-open")[0]["work_files"]]
        before = [(p.stat().st_ino, p.stat().st_mtime_ns) for p in sources]
        self.judge()
        self.assertEqual(before, [(p.stat().st_ino, p.stat().st_mtime_ns) for p in sources])
        XT.write(next(p for p in sources if p.name == "a.py"), "pri")
        self.done(self.judge(), calls=3)
        self.assertEqual(sha(b"print(2)\n"), self.sent(3)["scripts/a.py"])

    def test_p2_a_left_out_file_is_in_no_file_and_named(self):
        self.put(self.wt, "scripts/a.py", "print(2)\n")
        self.put(self.wt, "scripts/key.py", f"KEY = '{TOKEN}'\n")
        self.save(self.wt, "work")
        self.refused(self.judge(), "scripts/key.py")
        self.done(self.judge("--leave-out", "scripts/key.py"))
        files = self.files()
        self.assertNotIn("scripts/key.py", files)
        self.assertNotIn(b"key.py", files["demo-judge-diff.patch"])
        self.assertFalse([n for n, d in files.items() if TOKEN.encode() in d])
        self.assertRegex(self.brief(), r"(?i)left out[^\n]*scripts/key\.py")

    def test_the_projects_records_are_never_part_of_the_patch(self):
        self.put(self.wt, ".gitignore", "/.claude/devenv.local.md\n")
        self.put(self.wt, ".improve/engine/demo-note.md", "a record in a commit\n")
        self.put(self.wt, "scripts/a.py", "print(2)\n")
        self.save(self.wt, "work and a record")
        self.refused(self.judge("--also", ".improve/engine/demo-note.md"), "--also")
        self.done(self.judge())
        self.assertFalse([n for n, d in self.files().items() if b"a record in a commit" in d or b"demo-note" in d])
        self.assertRegex(self.brief(), r"Left out[^\n]*\.improve/ ")

    def test_p3_no_name_and_no_mail_set(self):
        self.change()
        git(self.top, "config", "--unset", "user.name")
        git(self.top, "config", "--unset", "user.email")
        proc = self.judge()
        self.done(proc)
        for key in ("user.name", "user.email"):
            self.assertRegex(proc.stdout + proc.stderr, rf"notice: [^\n]*{re.escape(key)}")

    def test_p3_the_name_inside_another_word(self):
        git(self.top, "config", "user.name", "rint")
        self.change("print(2)  # printed\n")
        self.done(self.judge("--dry-run"), calls=0)
        git(self.top, "config", "user.name", "Quill")
        self.change("print(3)  # by Quill\n")
        self.refused(self.judge(), "git user name")

    def test_p4_documents_only_and_a_removed_file(self):
        self.change("It answers two.\n", "docs/a.md")
        git(self.wt, "rm", "-q", "scripts/gone.py")
        self.save(self.wt, "gone")
        self.done(self.judge())
        self.assertEqual({"demo-judge-xv-brief.md", "demo-judge-diff.patch"}, set(self.files()))

    def test_p5_the_integration_branch_merged_in(self):
        self.change()
        self.put(self.top, "scripts/other.py", "print('other unit')\n")
        self.save(self.top, "another unit")
        git(self.wt, "merge", "-q", "--no-edit", "main")
        self.done(self.judge())
        self.assertNotIn(b"other.py", self.files()["demo-judge-diff.patch"])
        self.assertNotIn("scripts/other.py", self.files())

    def test_p5_the_unit_is_in_the_repository_itself(self):
        self.order(write="`scripts/a.py` · 브랜치 `main`(커밋 1개)", tree="`.`")
        self.put(self.top, "scripts/a.py", "print(2)\n")
        self.save(self.top, "work")
        self.done(self.judge())
        self.assertEqual(b"print(2)\n", self.files()["scripts/a.py"])

    def test_p6_a_handed_off_run_goes_on_without_another_open(self):
        self.change()
        self.scenario({"events": [], "exit": 0, "answer": "no end line"}, answer())
        slow = ("--deadline-seconds", "2", "--retry-delays", "1.5,1.5")
        first = self.judge(times=slow, patch="m.CALL_LIFETIME_SECONDS = 3.5 + 1.01\nm.delay_at = lambda delays, i: 2.6")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        self.assertEqual("call", self.result(first)["next"], first.stdout + first.stderr)
        self.assertIn("same command", self.next_line(first))
        self.done(self.judge(times=slow), calls=2)
        self.assertEqual(1, len(self.ledger(kind="stage-open")))
        self.assertEqual([], self.ledger(kind="resume"))

    def test_p6_a_handed_off_run_whose_files_changed_is_opened_again(self):
        self.change()
        self.scenario({"events": [], "exit": 0, "answer": "no end line"}, answer())
        slow = ("--deadline-seconds", "2", "--retry-delays", "1.5,1.5")
        self.judge(times=slow, patch="m.CALL_LIFETIME_SECONDS = 3.5 + 1.01\nm.delay_at = lambda delays, i: 2.6")
        self.change("print(4)\n")
        self.done(self.judge(times=slow), calls=2)
        self.assertEqual(2, len(self.ledger(kind="stage-open")))
        self.assertEqual(sha(b"print(4)\n"), self.sent(2)["scripts/a.py"])

    def test_b5_an_answer_that_is_there_is_not_asked_for_again(self):
        self.change()
        line = self.done(self.judge())
        again = self.judge()
        self.assertEqual(line, self.done(again))
        self.assertIn("demo-judge round 1", again.stdout)
        self.assertEqual(1, len(self.ledger(kind="attempt-end")))

    def test_b9_a_question_without_an_answer_is_said(self):
        self.change()
        self.ask(own="- Is the count right?")
        self.scenario(answer(questions=("Q1 · none", "Q3 · not answered: policy", "Q4 · none", "Q5: none")))
        proc = self.judge()
        self.done(proc)
        self.assertIn("\nQ5. Is the count right?", self.brief())
        said = [ln for ln in proc.stdout.splitlines() if "not answered" in ln]
        self.assertEqual([["Q2", "Q3"]], [re.findall(r"[QF][0-9]+", ln) for ln in said])

    def test_b9_every_question_answered_says_nothing(self):
        self.change()
        proc = self.judge()
        self.done(proc)
        self.assertNotIn("not answered", proc.stdout)

    def test_b10_a_read_outside_the_work_folder(self):
        self.change()
        outside = XT.command_item("x")
        outside["item"]["command"] = "/bin/zsh -lc 'cat scripts/a.py; cat /etc/hosts'"
        self.scenario(XT.completed(answer=answer(), events=[outside, {"type": "turn.completed"}]))
        for _ in range(2):  # the second run (B5) makes the same check and calls nothing
            line = self.done(self.judge())
            self.assertIn("show", line)
            self.assertIn("1 read", line)
            self.assertNotIn("review record", line)

    def test_b10_an_events_file_that_cannot_be_read(self):
        self.change()
        self.done(self.judge())
        (self.xv / f"demo-judge-xv-S1-{TOOL}-a1-events.jsonl").unlink()
        line = self.done(self.judge())
        self.assertNotIn("review record", line)
        self.assertIn("show", line)

    def test_b10_an_events_file_that_is_empty_or_broken(self):
        self.change()
        self.done(self.judge())
        events = self.xv / f"demo-judge-xv-S1-{TOOL}-a1-events.jsonl"
        whole = events.read_text(encoding="utf-8")
        for text in ("", "\n", whole + '{"type": "item.comp', whole + "[1]\n"):
            with self.subTest(text=text[-20:]):
                XT.write(events, text)
                line = self.done(self.judge())
                self.assertNotIn("review record", line)
                self.assertIn("show", line)

    def test_two_answers_under_one_name_are_shown_to_the_user(self):
        self.change()
        self.done(self.judge())
        XV.ledger_append(self.xv, "demo-judge", {"kind": "attempt-end", "stage": "S1", "lane": TOOL, "attempt": "a2",
                                                 "outcome": "completed", "reason": "ok", "answer_sha256": "0" * 64})
        self.assertIn("show", self.refused(self.judge(), "2 completed", calls=1))

    def test_a_call_that_fails_says_the_next_step(self):
        self.change()
        self.scenario(XT.unauthorized())
        proc = self.judge()
        self.assertEqual(("user-action", "unauthorized"), tuple(self.result(proc)[k] for k in ("outcome", "reason")))
        self.assertIn("same command", self.next_line(proc))
        self.assertIn("not logged in", proc.stderr)
        self.scenario(answer())
        self.done(self.judge(), calls=2)


class ConfirmTests(Case):
    """The confirmation round: its name, the fixed findings, the two patches, and the commit the round before saw."""

    def test_the_second_round_holds_the_fixed_findings_and_both_patches(self):
        base = git(self.top, "rev-parse", "HEAD")
        old = self.first_round(FINDING, "scripts/a.py:2 · regress: the other thing (read)")
        self.put(self.wt, "tests/test_a.py", "import unittest  # fixed\n")
        self.put(self.wt, "scripts/a.py", "print(3)\n")
        tip = self.save(self.wt, "fix")
        self.scenario(answer(), answer(questions=("F1 · closed (a.py:1)", "F2: closed (a.py:2)", "Q1 · none", "Q2 · none")))
        proc = self.judge()
        line = self.done(proc, calls=2)
        stem = "demo-judge-r2"
        files = self.files(stem)
        self.assertEqual({f"{stem}-xv-brief.md", f"{stem}-fix.patch", f"{stem}-diff.patch", "scripts/a.py",
                          "tests/test_a.py"}, set(files))
        self.assertEqual({n: sha(d) for n, d in files.items()}, self.sent(2))
        for name, start in ((f"{stem}-fix.patch", old), (f"{stem}-diff.patch", base)):
            self.assertEqual(subprocess.run(["git", "-C", str(self.wt), "diff", start, tip], capture_output=True,
                                            check=True).stdout, files[name])
        brief = self.brief(stem)
        self.assertIn(f"\nF1. H1 · {FINDING}\n", brief)
        self.assertIn("\nF2. H2 · scripts/a.py:2 · regress: the other thing (read)\n", brief)
        for tag in ("[H not closed]", "[H same cause]", "[H new]"):
            self.assertIn(tag, brief)
        self.assertEqual(["Q1", "Q2"], re.findall(r"(?m)^(Q[0-9]+)\. ", brief))
        self.assertIn(old[:12], brief)
        self.assertNotIn("not answered", proc.stdout)
        self.assertIn("demo-judge-verdict.r2.md", line)
        self.assertIn("recorded: demo-judge round 2: H 0", self.record(line))
        self.assertEqual("demo-judge", RR.key_of(Path("demo-judge-verdict.r2.md")))

    def confirmed(self, *lines, h=()):
        """The `next:` line of round 2 whose answer holds the lines `lines` about the two fixed findings."""
        self.first_round(FINDING, "scripts/a.py:2 · regress: the other thing (read)")
        self.change("print(3)\n")
        self.scenario(answer(h, questions=(*lines, "Q1 · none", "Q2 · none")))
        line = self.done(self.judge(), calls=2)
        self.assertEqual(line, self.done(self.judge(), calls=2))  # the answer that is there passes the same check
        return line

    def shown(self, line, which):
        self.assertIn("show this to the user", line)
        self.assertNotIn("review record", line)
        self.assertEqual([which], sorted(set(re.findall(r"\bF[0-9]+\b", line))))

    def test_a_fixed_finding_without_an_answer_goes_to_the_user(self):
        self.shown(self.confirmed("F1 · closed (a.py:1)"), "F2")

    def test_a_fixed_finding_said_not_answered_goes_to_the_user(self):
        self.shown(self.confirmed("F1 · not answered: too long", "F2 · closed (a.py:2)"), "F1")

    def test_a_fixed_finding_not_closed_without_its_h_line_goes_to_the_user(self):
        self.shown(self.confirmed("F1 · closed (a.py:1)", "F2 · not closed (H1)"), "F2")

    def test_a_fixed_finding_closed_in_bold_or_code_is_recorded(self):
        self.assertIn("review record", self.confirmed("**F1** · closed (a.py:1)", "F2 · **`closed`** (a.py:2)"))

    def test_a_fixed_finding_not_closed_with_its_h_line_is_recorded(self):
        line = self.confirmed("F1 · closed (a.py:1)", "F2 · not closed (H1)",
                              h=("scripts/a.py:2 · [H not closed] regress: the other thing (read)",))
        self.assertIn("review record", line)

    def test_the_named_round_is_the_same_as_the_one_worked_out(self):
        self.first_round(FINDING)
        self.change("print(3)\n")
        self.done(self.judge("--round", "2"), calls=2)

    def by_hand(self, brief="read demo-judge\n"):
        """start, open and call typed by hand for round 1."""
        script = [sys.executable, str(TREE / "scripts" / "cross_verify_run.py")]
        at = ["--area", str(self.xv), "--name", "demo-judge"]
        source = self.put(self.tmp, "hand-brief.md", brief)
        work = Path(tempfile.gettempdir()).resolve() / f"judge-prep-hand-{os.getpid()}"
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        for more in (["start"], ["open", "--stage", "1", "--work-folder", str(work), "--file",
                                 f"demo-judge-xv-brief.md={source}"],
                     ["call", "--stage", "1", "--model", MODEL, "--effort", "high"]):
            proc = subprocess.run([*script, more[0], *at, *more[1:]], capture_output=True, text=True, encoding="utf-8",
                                  env=self.env(), cwd=str(self.top), timeout=60)
            self.assertIn("outcome=completed", proc.stdout, proc.stderr)
        return proc.stdout

    def test_a_call_by_hand_after_a_failed_one_does_not_take_its_commit(self):
        """judge failed at A, B was called by hand and recorded, C is the fix: A is not what round 1 judged."""
        self.change()
        self.scenario(XT.unauthorized(), answer([FINDING]))
        self.judge()
        self.change("print(3)\n")
        self.by_hand()
        self.assertEqual([True, False], ["opened" in r for r in self.ledger(kind="attempt-start")])
        self.assertIn("round 1: H 1", self.record(
            f"`<python> x review record {self.top} {self.area / 'demo-judge-verdict.md'}`"))
        self.change("print(4)\n")
        line = self.refused(self.judge(), "opened by hand", calls=2)
        for word in ("start", "open", "call", "--name demo-judge-r2"):
            self.assertIn(word, line)

    def test_the_same_files_opened_by_hand_during_a_retry_wait_are_not_the_attempts(self):
        """The start line of an attempt judge made names its stage-open line, which no other line of the same files is."""
        old = self.change()
        self.scenario({"events": [], "exit": 0, "answer": "no end line"}, answer([FINDING]), answer())
        proc = self.judge(patch="real = m.Call.pause\n"
                                "def late(self, seconds):\n"
                                "    line = [r for r in self.records() if r['kind'] == 'stage-open'][-1]\n"
                                "    kept = {k: line[k] for k in ('kind', 'stage', 'lane', 'work_files', 'input_sha256')}\n"
                                "    m.ledger_append(self.area, self.stem, {**kept, 'work_folder': '/nowhere'})\n"
                                "    return real(self, seconds)\n"
                                "m.Call.pause = late")
        self.record(self.done(proc, calls=2))
        self.assertEqual(2, len(self.ledger(kind="stage-open")))
        self.change("print(3)\n")
        self.done(self.judge(), calls=3)
        self.assertIn(old[:12], self.brief("demo-judge-r2"))

    def test_only_the_stage_open_of_the_completed_attempt_counts(self):
        """Not one written after it, and not one another process wrote between its open and its start."""
        old = self.first_round(FINDING)
        tip = self.change("print(3)\n")
        ledger = XV.ledger_file(self.xv, "demo-judge")
        lines = ledger.read_text(encoding="utf-8").splitlines()
        other = json.dumps({"kind": "stage-open", "stage": "S1", "lane": TOOL, "base": tip, "tip": tip, "asked": ["Q9"],
                            "work_folder": "/nowhere", "work_files": [], "input_sha256": {"worklist": "0" * 64}})
        at = next(i for i, ln in enumerate(lines) if '"attempt-start"' in ln)
        XT.write(ledger, "\n".join([*lines[:at], other, *lines[at:], other]) + "\n")
        self.done(self.judge(), calls=2)
        self.assertIn(old[:12], self.brief("demo-judge-r2"))

    def test_no_commit_since_the_round_before(self):
        self.first_round(FINDING)
        self.refused(self.judge(), "since round 1", calls=1)

    def test_a_verdict_file_that_is_not_the_recorded_one(self):
        self.first_round(FINDING)
        self.change("print(3)\n")
        self.put(self.area, "demo-judge-verdict.md", "pass\nH 0 · M 0 · L 0\n")
        self.refused(self.judge(), "demo-judge-verdict.md", calls=1)

    def merged(self, theirs):
        """The round before, then the integration branch with `theirs` merged in, then the fix."""
        self.first_round(FINDING)
        self.put(self.top, theirs, "print('other unit')\n")
        self.put(self.top, "scripts/far.py", "print('other unit')\n")
        self.save(self.top, "another unit")
        merge = subprocess.run(["git", "-C", str(self.wt), "merge", "-q", "--no-edit", "main"], capture_output=True)
        if merge.returncode:
            self.put(self.wt, theirs, "print('both')\n")
            self.save(self.wt, "merged by hand")
        self.change("print(3)\n", "scripts/fix.py")
        self.done(self.judge(), calls=2)
        files = self.files("demo-judge-r2")
        self.assertNotIn("scripts/far.py", files)
        self.assertNotIn(b"far.py", files["demo-judge-r2-diff.patch"])
        return files["demo-judge-r2-fix.patch"], self.brief("demo-judge-r2")

    def test_a_merge_between_the_rounds_is_taken_out_of_the_fix(self):
        patch, brief = self.merged("scripts/other.py")
        self.assertIn(b"fix.py", patch)
        self.assertNotIn(b"other.py", patch)
        self.assertIn("taken out", brief)
        self.assertNotIn("could not be told apart", brief)

    def test_a_merge_that_cannot_be_taken_out_is_said(self):
        patch, brief = self.merged("scripts/a.py")
        self.assertIn(b"fix.py", patch)
        self.assertIn("could not be told apart", brief)

    def test_no_merge_says_neither(self):
        self.first_round(FINDING)
        self.change("print(3)\n")
        self.done(self.judge(), calls=2)
        brief = self.brief("demo-judge-r2")
        self.assertNotIn("taken out", brief)
        self.assertNotIn("could not be told apart", brief)


if __name__ == "__main__":
    unittest.main()
