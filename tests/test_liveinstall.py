"""Tests for the install gate: `## live-install` of the user layer names the clone a plugin is installed from and the
repository that keeps the live ledger, and hook_read.py lets a call move that clone only to a commit with a green live
record (order liveinstall, C-45). The names P<n> and N<n> are the scenarios of the design memo.

GateCase holds a temporary home, a source repository `origin` (commits C1 on main, C2 on fix/x, and their merge) and
`clone`, detached at C1 with FETCH_HEAD at C2, as an install leaves it. The hook is asked in this process, with HOME set
to the temporary home; no command it is asked about runs. The rows of the ledger are written here as `live record`
writes them, and EndToEndTests has them written by the command itself.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_livegate as livegate  # noqa: E402  the sandbox of the live ledger; its test classes are not imported
from test_dispatch_check import ROOT, git as run_git  # noqa: E402

LAYER = "~/.claude/devenv.local.md"
REST = "## values\n- a: 1\n"
NO_RECORD, ALONE, ONLY = "no green live record", "call it alone", "only checkout --detach"
AS_USER = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
SEVEN = ("context-guard", "lane-ledger", "project-off", "dispatch-check", "review-rounds", "cross-verify",
         "baseline-skip")


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_install_gate", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook_read, evidence_seal, rules_layer = load("hook_read"), load("evidence_seal"), load("rules_layer")


def git(where, *args):
    return run_git(where, *AS_USER, *args).stdout.strip()


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class GateCase(unittest.TestCase):
    WHO = (False,)  # the callers a command is asked for: False the main session, True a subagent

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        kept = tempfile.TemporaryDirectory()
        cls.addClassCleanup(kept.cleanup)
        cls.kept = Path(kept.name).resolve() / "case"
        origin, clone = cls.kept / "origin", cls.kept / "clone"
        origin.mkdir(parents=True)
        git(origin, "init", "-q", "-b", "main")
        put(origin / ".gitignore", ".claude/\n.improve/\n")
        put(origin / "scripts" / "x.py", "x = 1\n")
        git(origin, "add", "-A")
        git(origin, "commit", "-q", "-m", "one")
        c1 = git(origin, "rev-parse", "HEAD")
        git(cls.kept, "clone", "-q", str(origin), str(clone))
        git(clone, "checkout", "-q", "--detach", c1)
        git(origin, "checkout", "-q", "-b", "fix/x")
        put(origin / "scripts" / "x.py", "x = 2\n")
        git(origin, "commit", "-q", "-am", "two")
        c2 = git(origin, "rev-parse", "HEAD")
        git(origin, "checkout", "-q", "main")
        git(origin, "merge", "-q", "--no-ff", "-m", "merge", "fix/x")
        cls.c1, cls.c2, cls.merged = c1, c2, git(origin, "rev-parse", "HEAD")
        git(clone, "fetch", "-q", str(origin), "main")
        git(clone, "fetch", "-q", str(origin), "fix/x")
        put(origin / ".claude" / "devenv.local.md", "## live-gate\nlive: scripts/**\n")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve() / "case"
        shutil.copytree(self.kept, self.tmp, symlinks=True)
        self.origin, self.clone, self.home = self.tmp / "origin", self.tmp / "clone", self.tmp / "home"
        self.claude = self.home / ".claude"
        self.seals = self.origin / ".improve" / "state" / "dispatch-seal"
        self.layer = self.claude / "devenv.local.md"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        patch = mock.patch.dict(os.environ, dict(clean, HOME=str(self.home), USERPROFILE=str(self.home)), clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.on()
        self.markets({"m": self.clone})

    # --- the settings --------------------------------------------------------------------------------------
    def on(self, *lines):
        """The user layer with the gate on (the right line, or `lines` in its place)."""
        body = "\n".join(lines or [f"install: {self.clone} {self.origin}"])
        put(self.layer, f"{REST}\n## live-install\n{body}\n")

    def off(self):
        put(self.layer, REST)

    def markets(self, folders):
        put(self.claude / "plugins" / "known_marketplaces.json", json.dumps({
            "g": {"source": {"source": "github", "repo": "o/r"}, "installLocation": "/x", "lastUpdated": "t"},
            **{name: {"source": {"source": "directory", "path": str(path)}, "installLocation": str(path),
                      "lastUpdated": "t"} for name, path in folders.items()}}))

    def row(self, commit, order="demo", green=3, red=0, unrun=0, k=3):
        """One result as `dispatch live record` leaves it: the copy of the result file and the ledger's line."""
        text = (f"# r\n\nLive result: order {order} · commit {commit} · green {green} · red {red} · unrun {unrun}\n")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        copy = f"live/{order}-{commit[:12]}-{digest[:12]}.md"
        put(self.seals / copy, text)
        line = {"order": order, "area": str(self.origin / ".improve" / "engine"), "branch": "fix/x", "commit": commit,
                "green": green, "red": red, "unrun": unrun, "k": k, "file": "r.md", "sha256": digest, "copy": copy,
                "made_ns": 1, "made": "t"}
        with (self.seals / "live.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")
        return self.seals / copy

    # --- the calls -----------------------------------------------------------------------------------------
    def ask(self, tool, tool_input, cwd=None, sub=False):
        """(the refusal's text or None, the counters)."""
        data = {"session_id": "s-1", "cwd": str(cwd or self.origin), "hook_event_name": "PreToolUse",
                "transcript_path": str(self.claude / "projects" / "x" / "s-1.jsonl"), "tool_name": tool,
                "tool_input": tool_input}
        if sub:
            data.update(agent_id="a0123456789abcdef", agent_type="t-impl")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out, counters, _ = hook_read.judged(data, None)
        self.assertEqual("", err.getvalue())
        if out is None:
            return None, counters
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        return out["hookSpecificOutput"]["permissionDecisionReason"], counters

    def denied(self, command, *needles, cwd=None):
        """Refused by the install gate, for each of WHO, with each needle in the text."""
        for sub in self.WHO:
            text, counters = self.ask("Bash", {"command": command}, cwd, sub)
            self.assertIsNotNone(text, f"let through (subagent {sub}): {command}")
            self.assertEqual({"guard": 23, "unknown": 0}, counters, text)
            for needle in needles:
                self.assertIn(needle, text)
        return text

    def passes(self, *commands, cwd=None):
        for command in commands:
            for sub in self.WHO:
                with self.subTest(command=command, sub=sub):
                    self.assertIsNone(self.ask("Bash", {"command": command}, cwd, sub)[0])

    @property
    def move(self):
        return f"git -C {self.clone} checkout --detach"


class ScenarioTests(GateCase):
    WHO = (False, True)

    def real_forms(self):
        """The forms of the installs of record, each a checkout alone behind a literal assignment, and the plain one."""
        return ("I=../clone && git -C $I checkout --detach FETCH_HEAD",
                f"W={self.tmp}; git -C $W/clone checkout --detach FETCH_HEAD",
                f"{self.move} FETCH_HEAD", f"{self.move} {self.c2}")

    def test_p7_a_checkout_of_a_commit_without_a_record_is_refused_with_the_commit_and_the_next_command(self):
        for command in self.real_forms() + (f"{self.move} {self.c2[:9]}", f"{self.move} -q FETCH_HEAD 2>&1"):
            with self.subTest(command=command):
                self.denied(command, NO_RECORD, self.c2, "version order", "dispatch live record <order file>",
                            str(self.origin), "outside the tool calls")

    def test_a_checkout_of_a_commit_with_a_green_record_passes(self):
        self.row(self.c2)
        self.passes(*self.real_forms(), f"{self.move} {self.c2[:9]}", f"git -C {self.clone} checkout -q --detach {self.c2} 2>&1",
                    f"{self.move} --quiet FETCH_HEAD > /dev/null", f"timeout 60 {self.move} FETCH_HEAD",
                    f'I="{self.clone}"\ngit -C "${{I}}" checkout -d FETCH_HEAD')
        self.passes("git checkout --detach FETCH_HEAD", cwd=self.clone)
        self.denied(f"{self.move} {self.c1}", NO_RECORD, self.c1)  # the green record is of another commit

    def test_p8_a_checkout_joined_with_another_command_is_refused_with_the_checkout_alone(self):
        self.row(self.c2)
        fetch = f"git -C $I fetch -q {self.origin} fix/x"
        whole = (f"I=../clone && git -C $I status --short | wc -l && {fetch} 2>&1 | tail -1 && git -C $I rev-parse "
                 "--short FETCH_HEAD && git -C $I checkout --detach FETCH_HEAD 2>&1 | tail -1 && git -C $I log -1")
        for command in (f"{self.move} FETCH_HEAD && claude plugin update p@m", f"I=../clone && {fetch} && git -C $I "
                        "checkout --detach FETCH_HEAD", "I=../clone && git -C $I checkout --detach FETCH_HEAD || echo failed",
                        f"W={self.tmp}; git -C $W/clone checkout --detach FETCH_HEAD 2>&1 | tail -1", whole,
                        f"if git -C ../clone fetch; then {self.move} FETCH_HEAD; fi",
                        f"cd {self.clone} && git checkout --detach FETCH_HEAD"):
            with self.subTest(command=command):
                self.denied(command, ALONE, f"`{self.move} FETCH_HEAD`")

    def test_p12_a_merge_commit_that_is_no_tip_of_an_order_is_refused(self):
        self.row(self.c2)
        self.denied(f"{self.move} {self.merged}", NO_RECORD, self.merged, "version order", "dispatch live record")

    def test_p13_every_other_way_to_move_it_is_refused(self):
        self.row(self.c2)
        at = f"git -C {self.clone}"
        for tail in ("pull", f"reset --hard {self.c2}", "checkout main", f"checkout {self.c2}", "checkout -b x", "switch main",
                     "checkout -- scripts/x.py", f"checkout --detach {self.c2} -- scripts/x.py", "checkout --force "
                     f"--detach {self.c2}", "merge fix/x", "restore scripts/x.py", "rebase main", "cherry-pick x", "revert x",
                     "am x", "apply x.patch", "stash", "stash pop", "read-tree x", "checkout-index -a",
                     f"update-ref HEAD {self.c2}", "symbolic-ref HEAD refs/heads/main", "bisect start"):
            with self.subTest(command=tail):
                self.denied(f"{at} {tail}", ONLY, f"`{self.move} <commit>`")

    def test_p14_a_plugin_command_of_a_marketplace_in_the_clone_is_judged_by_its_head(self):
        commands = ("claude plugin update p@m", "claude plugin install p@m", "claude plugins i -s user p@m 2>&1 | tail -2")
        for command in commands:
            with self.subTest(command=command):
                self.denied(command, NO_RECORD, self.c1, "dispatch live record")
        self.passes("claude plugin update p", "claude plugin update p@g", "claude plugin update p@none",
                    "claude plugin list", "claude plugin marketplace update m", "echo claude plugin update p@m")
        self.markets({"m": self.clone, "other": self.origin})
        self.passes("claude plugin update p@other")
        self.row(self.c1)
        self.passes(*commands)
        self.denied(f"claude plugin update p@m && git -C {self.clone} pull", ONLY)  # the rest of the call is judged too

    def test_p14_a_list_of_marketplaces_that_cannot_be_read_keeps_the_answer(self):
        path = self.claude / "plugins" / "known_marketplaces.json"
        for text in ("{", "[]", '{"m": 1}', '{"m": {"source": "directory"}}'):
            path.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.passes("claude plugin update p@m")
        path.unlink()
        self.passes("claude plugin update p@m")

    def test_n1_n4_without_the_section_every_command_keeps_its_answer(self):
        commands = self.real_forms() + (f"git -C {self.clone} pull", f"git -C {self.clone} reset --hard {self.c2}",
                                        f"{self.move} {self.c2} && claude plugin update p@m", "claude plugin update p@m")
        self.off()
        self.passes(*commands)
        put(self.origin / ".claude" / "devenv.local.md",  # the project layer's section is not read
            f"## live-gate\nlive: scripts/**\n\n## live-install\ninstall: {self.clone} {self.origin}\n")
        self.passes(*commands)
        put(self.layer, f"{REST}```\n## live-install\ninstall: {self.clone} {self.origin}\n```\n")  # in a fence: a text
        self.passes(*commands)
        self.layer.unlink()
        self.passes(*commands)

    def test_n2_a_subagent_still_records_no_result(self):
        text, counters = self.ask("Bash", {"command": "python3 ~/.claude/scripts/devenv_engine.py dispatch live record a "
                                                      "b"}, sub=True)
        self.assertEqual((15, hook_read.SUBAGENT_DISPATCH_REASON), (counters["guard"], text))

    def test_n3_a_merge_by_hand_in_another_repository_passes(self):
        self.passes("git merge --no-ff fix/x")


class HarmlessTests(GateCase):
    """What the gate leaves as it was, with the section on and no record at all."""

    def test_the_clone_may_be_read_and_fetched(self):
        at = f"git -C {self.clone}"
        self.passes(*(f"{at} {tail}" for tail in (
            "log --oneline -3", "status --short", "diff HEAD", f"fetch -q {self.origin} fix/x", "rev-parse FETCH_HEAD",
            "describe --tags", "branch --show-current", "worktree list", "cat-file -t HEAD", "merge-base HEAD FETCH_HEAD",
            "remote -v", "stash list", "stash show", "bisect log", "apply --check x.patch", "apply --stat x.patch",
            "symbolic-ref -q HEAD", "checkout")), f"{at} fetch {self.origin} fix/x || echo failed",
            f"cd {self.clone} && git status --short && git log -1", f"{at} status --short; git checkout main")

    def test_another_repository_may_move(self):
        git(self.tmp, "init", "-q", "other")
        self.passes("git checkout fix/x", "git reset --hard HEAD~1", "git pull", "git -C ../other checkout -b y",
                    "I=../other && git -C $I checkout main || echo failed", "I=../clone; I=../other; git -C $I pull",
                    f"git -C {self.clone} log -1 && git merge fix/x", "git worktree add ../wt -b z", "git stash",
                    f"git -C {self.clone}-old pull", f"git -C {self.clone} log -1; cd ../other && git checkout main",
                    f"git worktree add {self.tmp}/wt2 {self.c2}")

    def test_a_text_that_only_names_the_clone_passes(self):
        self.passes(f"echo 'git -C {self.clone} checkout --detach {self.c2}'", f"grep -rn 'git -C {self.clone} pull' notes.md",
                    f"cat > notes.md <<'E'\ngit -C {self.clone} checkout main\nE", f"git commit -m 'git -C {self.clone} pull'",
                    f"ls {self.clone}", f"python3 {self.clone}/scripts/x.py checkout")

    def test_a_command_whose_folder_is_not_certain_keeps_its_answer(self):
        """The limits the README names: the gate says nothing where it does not know what the command moves."""
        self.passes("pushd ../clone && git checkout main", "(cd ../clone && git checkout main)",
                    "GIT_DIR=../clone/.git git checkout main", "git -C $UNSET_FOLDER checkout main",
                    "I=$(ls -d ../clone) && git -C $I pull", "[ -d x ] && cd ../clone; git checkout main")


class TargetTests(GateCase):
    def test_every_certain_spelling_of_the_clone_counts(self):
        (self.tmp / "link").symlink_to(self.clone)
        out = "checkout --detach FETCH_HEAD"
        for command in (f"git -C ../clone {out}", f"git -C ../link {out}", f"git -C {self.tmp} -C clone {out}",
                        f"git -c core.pager=cat -C ../clone {out}", f"git -C ../clone -c a.b=c --no-pager {out}",
                        f"git --git-dir=../clone/.git --work-tree=../clone {out}", f"git -C ../clone/scripts {out}",
                        f"git --git-dir ../clone/.git --work-tree ../clone {out}", f"git --work-tree=../clone {out}",
                        f"git --git-dir=../clone/.git {out}", f"git -C .. --git-dir=clone/.git {out}",
                        f"env -C ../clone git {out}", f"(git -C ../clone {out})"):
            with self.subTest(command=command):
                self.denied(command, NO_RECORD, self.c2)
        self.denied(f"git {out}", NO_RECORD, self.c2, cwd=self.clone)
        self.denied("git pull", ONLY, cwd=self.clone / "scripts")

    def test_a_folder_change_before_it_is_followed(self):
        for command in ("cd ../clone && git pull", "cd ../clone; git pull | tail -1", "cd ../clone || exit 1; git pull",
                        "I=../clone; cd $I && git pull || echo failed", "cd ../clone\nif true; then git pull; fi",
                        f"cd scripts && git -C {self.clone} pull", "cd scripts && I=../../clone && git -C $I pull",
                        "git -C ../clone pull; cd scripts", "bash -c 'cd ../clone && git pull'",
                        "cd ../clone && X=1; git pull"):
            with self.subTest(command=command):
                self.denied(command, ONLY)

    def test_a_variable_set_once_is_read_wherever_else_its_name_stands(self):
        """The name may stand in an option (`-C`), a path or a text: only a second binding makes its value unknown."""
        for command in ("C=../clone; git -C $C pull", f"C={self.clone}; git -C $C pull", f'C={self.clone}; git -C "${{C}}" pull',
                        f"clone={self.clone}; git -C $clone pull", 'I=../clone; echo "I moved"; git -C $I pull',
                        "P=../clone; grep -P x notes.md; git -C $P pull", "C=../clone; export C; git -C $C pull",
                        "C=../clone; echo 'for C in; read C; C=1'; git -C $C pull", "C=../clone; cd $C && git pull"):
            with self.subTest(command=command):
                self.denied(command, ONLY)
        out = "checkout --detach FETCH_HEAD"
        for command in (f"C={self.clone}; git -C $C {out}", f"clone={self.clone}; git -C $clone {out}"):
            with self.subTest(command=command):
                self.denied(command, NO_RECORD, self.c2)
        with self.subTest("joined"):
            self.denied(f'I=../clone; echo "I moved"; git -C $I {out}', ALONE, f"`{self.move} FETCH_HEAD`")
        with self.subTest("commit without a record"):
            self.denied(f"C={self.c2}; {self.move} $C", NO_RECORD, self.c2)
        self.row(self.c2)
        self.passes(f"C={self.c2}; {self.move} $C", f"C={self.clone}; git -C $C {out}")

    def test_a_variable_bound_again_keeps_the_answer(self):
        for again in ("C=../other", "C+=-old", "unset C", "read -r x C < f", "echo x | read C", "for C in a b; do echo; done",
                      "select C in a b; do echo; done", "while read C; do echo; done < f", "export C=../other", "C[1]=x",
                      "printf -v C x", "mapfile -t C < f", "getopts ab C", "((C=3))", "let C=3", "echo $((C+=1))",
                      "echo ${C:=x}", "eval 'C=../other'", "if C=../other; then echo; fi", "f() { local C=x; }"):
            with self.subTest(again=again):
                self.passes(f"C=../clone; {again}; git -C $C pull")
        self.passes("for C in ../clone; do git -C $C pull; done", "C=../clone git -C $C pull", "git -C $C pull; C=../clone")

    def test_a_commit_that_is_not_known_is_refused_with_a_fetch(self):
        self.row(self.c2)
        fetch = f"`git -C {self.clone} fetch {self.origin} <branch>`"
        for word in ("0" * 40, "nowhere", "deadbeef"):
            with self.subTest(word=word):
                self.denied(f"{self.move} {word}", "cannot be resolved", word, fetch)
        for word in ("$(git rev-parse HEAD)", "$C"):
            with self.subTest(word=word):
                self.denied(f"{self.move} {word}", "built at run time", fetch)

    def test_a_clone_named_through_a_link_or_with_a_blank_in_its_path_is_found(self):
        (self.tmp / "link").symlink_to(self.clone)
        self.on(f"install: {self.tmp}/link {self.origin}")
        self.denied(f"{self.move} {self.c2}", NO_RECORD)
        named = self.tmp / "the clone"
        self.clone.rename(named)
        self.on(f'install: "{named}" {self.origin}')
        self.denied(f"git -C '{named}' checkout --detach {self.c2}", NO_RECORD)
        self.denied(f"git -C '{named}' pull", ONLY, f"`git -C '{named}' checkout --detach <commit>`")


class LedgerTests(GateCase):
    def refused(self, *needles):
        return self.denied(f"{self.move} {self.c2}", *needles)

    def test_green_is_what_the_close_takes(self):
        for more, needle in (({"red": 1}, "red 1"), ({"unrun": 1}, "unrun 1"), ({"green": 2}, "green 2 < 3"),
                             ({"green": 4, "k": 5}, "green 4 < 5")):
            with self.subTest(more=more):
                shutil.rmtree(self.seals, ignore_errors=True)
                self.row(self.c2)
                self.passes(f"{self.move} {self.c2}")
                self.row(self.c2, **more)  # the last result of the order counts
                self.refused(NO_RECORD, "demo", needle)
        self.row(self.c2)
        self.passes(f"{self.move} {self.c2}")

    def test_every_order_with_a_result_of_the_commit_counts(self):
        self.row(self.c2, "one", red=1)
        self.row(self.c2, "two")
        self.refused(NO_RECORD, "one", "red 1")
        self.row(self.c2, "one")
        self.passes(f"{self.move} {self.c2}")

    def test_a_copy_changed_or_gone_and_a_line_that_says_other_than_its_copy_are_refused(self):
        copy = self.row(self.c2)
        text = copy.read_text(encoding="utf-8")
        copy.write_text(text + "more\n", encoding="utf-8")
        self.refused("is not the file recorded")
        copy.unlink()
        self.refused("cannot be read")
        copy = self.row(self.c2, red=1)
        ledger = self.seals / "live.jsonl"
        ledger.write_text(ledger.read_text(encoding="utf-8").replace('"red": 1', '"red": 0'), encoding="utf-8")
        self.refused("does not say what the result copy says")

    def test_a_line_that_cannot_be_read_after_the_result_is_refused_until_a_new_one(self):
        self.row(self.c2)
        with (self.seals / "live.jsonl").open("a", encoding="utf-8") as fh:
            fh.write('{"order": "demo", "red\n')
        self.refused("line 2", "cannot be read", "dispatch live record")
        self.row(self.c2)
        self.passes(f"{self.move} {self.c2}")

    def test_a_ledger_that_cannot_be_read_refuses_the_move_and_leaves_the_reads(self):
        reads = (f"git -C {self.clone} status --short", f"git -C {self.clone} fetch {self.origin} fix/x")
        (self.seals / "live.jsonl").mkdir(parents=True)
        self.refused("cannot be read", str(self.seals / "live.jsonl"),
                     f"in a terminal outside the tool calls: `{self.move} {self.c2}`")
        self.denied("claude plugin update p@m", "cannot be read", "outside the tool calls: `claude plugin update p@m`")
        self.passes(*reads)
        for repository in (self.tmp / "gone", self.home):  # no folder, and no repository
            self.on(f"install: {self.clone} {repository}")
            with self.subTest(repository=repository.name):
                self.refused("cannot be read", str(repository))
                self.passes(*reads)

    def test_the_improve_root_the_project_sets_is_the_one_read(self):
        put(self.origin / ".claude" / "devenv.local.md", "## paths\nimprove_root: work\n")
        self.row(self.c2)
        self.refused(NO_RECORD)
        shutil.move(self.origin / ".improve", self.origin / "work")
        self.passes(f"{self.move} {self.c2}")


class SectionTests(GateCase):
    def wrong(self):
        right = f"install: {self.clone} {self.origin}"
        return ((f"install: {self.clone}",), (f"install: ../clone {self.origin}",), (f"install: {self.clone} origin",),
                (right, right), (right, f"install: {self.tmp}/other {self.origin}"), (right, "# the clone"),
                (f"{right} now",), (f"- {right}", right))

    def points(self):
        return next((ln for ln in rules_layer.point_lines(self.origin, self.home) if ln.startswith("live-install · ")),
                    "no row")

    def test_a_wrong_line_refuses_the_moves_of_the_clone_and_nothing_else(self):
        self.row(self.c2)
        self.row(self.c1)
        for lines in self.wrong():
            self.on(*lines)
            with self.subTest(lines=lines):
                for command in (f"{self.move} {self.c2}", f"git -C {self.clone} pull", "claude plugin update p@m"):
                    self.denied(command, "`install:` line there is wrong", "line 5" if len(lines) == 1 else "line ", "by hand",
                                "install: <clone> <repository>")
                self.passes(f"git -C {self.clone} status --short", f"git -C {self.clone} fetch", "git checkout main",
                            "git pull", "claude plugin update p@g")

    def test_the_table_of_points_shows_the_section_and_its_fault(self):
        self.assertEqual("live-install · set (1 line) · project: none · user-only · a session may move an installed clone "
                         "to any commit", self.points())
        for lines in self.wrong():
            self.on(*lines)
            with self.subTest(lines=lines):
                shown = self.points().split(" · ")
                self.assertRegex(shown[1], r"\Ainvalid: line \d+: ")
                self.assertNotIn(str(self.tmp), shown[1])
        put(self.layer, "## live-install\n")
        self.assertIn("invalid: no `install: <clone> <repository>` line", self.points())
        self.off()
        put(self.origin / ".claude" / "devenv.local.md", f"## live-install\ninstall: {self.clone} {self.origin}\n")
        self.assertIn("live-install · (not set) · project: set (not read here) · user-only · ", self.points())

    def test_no_tool_call_writes_the_section(self):
        line = f"install: {self.clone} {self.origin}"
        path = str(self.layer)
        text = self.layer.read_text(encoding="utf-8")
        for sub in (False, True):
            for tool, call in (("Write", {"content": REST}), ("Write", {"content": text.replace("clone ", "other ")}),
                               ("Edit", {"old_string": line, "new_string": "install: /x /y"}),
                               ("Edit", {"old_string": "## live-install", "new_string": "## live-installs"})):
                with self.subTest(tool=tool, call=call, sub=sub):
                    refusal, counters = self.ask(tool, dict(call, file_path=path), sub=sub)
                    self.assertIn("the `## live-install` section", refusal or "passed")
                    self.assertEqual({"guard": 2, "unknown": 0}, counters)
            for command in (f"printf '## live-install\\n{line}\\n' >> {LAYER}", f"sed -i '' '/^## live-install/,$d' {LAYER}",
                            f"grep -A2 live-install {LAYER}"):  # the read too: a known false refusal of every section
                with self.subTest(command=command, sub=sub):
                    refusal, counters = self.ask("Bash", {"command": command}, sub=sub)
                    self.assertIn("the `## live-install` section", refusal or "passed")
                    self.assertEqual({"guard": 2, "unknown": 0}, counters)
        self.off()
        self.assertIn("the `## live-install` section", self.ask("Write", {"file_path": path, "content": text})[0] or "passed")

    def test_reads_of_the_file_and_changes_of_other_sections_pass(self):
        path, text = str(self.layer), self.layer.read_text(encoding="utf-8")
        for tool, call in (("Read", {"file_path": path}), ("Write", {"file_path": path, "content": text + "\n## x\n"}),
                           ("Edit", {"file_path": path, "old_string": "- a: 1", "new_string": "- a: 2"}),
                           ("Write", {"file_path": str(self.origin / ".claude" / "devenv.local.md"), "content": text})):
            with self.subTest(tool=tool):
                self.assertIsNone(self.ask(tool, call)[0])
        self.passes(f"cat {LAYER}", f"sed -i '' 's/a: 1/a: 2/' {LAYER}", "grep -rn live-install README.md")

    def test_the_words_of_the_other_sections_keep_their_reason(self):
        for word, name in (("agent-gate", "project-off"), ("context-guard", "context-guard"), ("baseline-skip",) * 2):
            with self.subTest(word=word):
                self.assertIn(f"the `## {name}` section",
                              self.ask("Bash", {"command": f"echo '{word} live-install' >> {LAYER}"})[0] or "passed")

    def test_the_refusal_of_a_permission_change_names_the_section(self):
        self.assertIn("`## live-install`", self.ask("Bash", {"command": f"chmod 600 {LAYER}"})[0])

    def test_the_seal_counts_the_section_only_while_it_is_there(self):
        old = evidence_seal.sections_digest
        for text in ("", REST, f"{REST}\n## context-guard\nwarn: 60\n", "### live-install\n"):
            found = [hook_read.guard_section(text, name) for name in SEVEN[:6]]
            before = hashlib.sha256(json.dumps(found, ensure_ascii=False).encode("utf-8")).hexdigest()
            with self.subTest(text=text):
                self.assertEqual(before, old(text.encode("utf-8")))
        on = self.layer.read_bytes()
        self.assertNotEqual(old(REST.encode("utf-8")), old(on))
        self.assertNotEqual(old(on), old(on.replace(b"install: ", b"install: /x")))
        changes = [(str(self.layer), "section changed")]
        self.assertIn("`## live-install`", evidence_seal.reason_text(changes, self.home, False))
        self.off()  # a machine without the section reads the text it read before
        self.assertIn(", `## baseline-skip`.\n", evidence_seal.reason_text(changes, self.home, False))


class EndToEndTests(livegate.LiveCase):
    """The gate behind the ledger the engine's own commands write, and the write list of TD-121."""

    def hook(self, command):
        data = {"session_id": "s-1", "cwd": str(self.top), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command}}
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "hook_read.py")], input=json.dumps(data), text=True,
                              capture_output=True, encoding="utf-8", timeout=60, cwd=str(self.top),
                              env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        self.assertEqual((0, ""), (proc.returncode, proc.stderr))
        return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if proc.stdout.strip() else None

    def clone_of(self):
        clone = self.tmp / "clone"
        run_git(self.tmp, "clone", "-q", str(self.top), str(clone))
        run_git(clone, "fetch", "-q", str(self.top), "feat/x")
        return clone

    def turn_on(self, clone):
        put(self.home / ".claude" / "devenv.local.md", f"## live-install\ninstall: {clone} {self.top}\n")

    def test_p0_the_merge_commit_is_refused_and_the_recorded_tip_installs(self):
        path = self.worked()
        clone = self.clone_of()
        move = f"git -C {clone} checkout --detach"
        self.assertIsNone(self.hook(f"{move} {self.tip()}"))
        self.turn_on(clone)
        self.assertIn(NO_RECORD, self.hook(f"{move} {self.tip()}") or "passed")
        self.recorded(path, green=2, red=1)
        self.assertIn("red 1", self.hook(f"{move} {self.tip()}") or "passed")
        self.recorded(path)
        self.assertIsNone(self.hook(f"{move} {self.tip()}"))
        self.closes(path, "--judged", "C8")
        self.merges(path)
        run_git(clone, "fetch", "-q", str(self.top), self.main)
        self.assertIn(NO_RECORD, self.hook(f"{move} FETCH_HEAD") or "passed")
        path.unlink()  # the order file is not read: the count is the one of the record
        self.assertIsNone(self.hook(f"{move} {self.tip()}"))

    def test_n4_the_live_gate_alone_leaves_the_checkout_and_holds_the_close(self):
        path = self.worked()
        self.layer(livegate.GATE)
        clone = self.clone_of()
        self.assertIsNone(self.hook(f"git -C {clone} checkout --detach {self.tip()}"))
        self.live_fails(path, "no live record")

    def test_td121_a_live_folder_named_as_a_worktree_of_its_own_hides_no_live_path(self):
        self.layer(livegate.GATE)
        items = "`scripts/x.py` · 브랜치 `feat/x`(커밋 1개)"
        for more in (" · worktree `../wt/scripts`(새로 생김)", " ; (worktree `../wt/scripts` 안) worktree `../wt/scripts`"
                     "(새로 생김)"):
            text = self.text(live=None, items=items + more)
            with self.subTest(more=more):
                proc = self.run_check("order", str(self.order(text=text)))
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("order: live row missing: the write list holds 1 live path", proc.stdout)
                self.assertIn("add - C<n> · live: `feat/x`", proc.stdout)
                self.assertFalse((self.seals / "demo.json").exists())
                proc = self.run_check("order", "--dry-run", str(self.order(text=self.text(items=items + more))))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def test_td121_a_tree_inside_another_is_still_read_as_its_own(self):
        """A path the deepest tree holds and no glob matches there asks for a row only when an outer tree's glob does."""
        self.layer("\n## live-gate\nlive: skills/**\n")
        text = self.text(live=None, items="`scripts/x.py` · 브랜치 `feat/x`(커밋 1개) · worktree `../wt/scripts`(새로 생김)")
        proc = self.run_check("order", "--dry-run", str(self.order(text=text)))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotRegex(proc.stdout, re.compile("live row"))


if __name__ == "__main__":
    unittest.main()
