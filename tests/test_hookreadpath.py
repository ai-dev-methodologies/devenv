"""Tests for the write target reading of scripts/hook_read.py (order hookreadpath, C-45): a Bash write whose path has
`..` in it, or whose target folder is given to cp, mv, install or ln with `-t` or `--target-directory`, is judged at
the place it reaches, so it is refused where the plain spelling is refused and passes where that place is not
guarded.

Calls are judged as text by decide (the main session) in this process and never run; the home, the claude folder
(the root, `<home>/.claude`) and the working folders are temporary folders, so the real home is never named. The
floor test also judges every call with the hook as it was at BASE (git archive of this repository); it is skipped
in a shallow clone only and fails where the commit is missing otherwise.
"""
import importlib.util
import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SID = "00000000-0000-4000-8000-0000000000aa"
HOOK_STATE, ENGINE, LANES, LEDGER, TRANSCRIPT = 13, 12, 6, 4, 3  # the counter `guard` of each refusal
BASE = "e1b6019"  # the commit before this unit: what it refused stays refused (fix pass 1, the floor)
# the six spellings of a target folder (order decision 4), `{d}` the folder and `{s}` the source
FORMS = ("-t {d} {s}", "-t{d} {s}", "-vt {d} {s}", "--target-directory {d} {s}", "--target-directory={d} {s}",
         "--targ={d} {s}")


def load(name, scripts=ROOT / "scripts", tag="under_test"):
    spec = importlib.util.spec_from_file_location(f"{name}_hookreadpath_{tag}", scripts / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")


class TargetReadingCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.root = self.home / ".claude"
        self.work = self.tmp / "work"
        for d in (self.root / "state" / "agent-naming-off", self.root / "state" / "agent-gate-off", self.work):
            d.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.spellings = ("~/.claude", str(self.root))  # the home sign and the claude folder's absolute path

    def judge(self, command, cwd=None, hook=hook_read):
        """(decision, counter guard, reason) for one Bash call of the main session."""
        data = {"session_id": SID, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command}, "cwd": str(cwd or self.work)}
        out, counters, _ = hook.decide(data, str(self.root))
        spec = (out or {}).get("hookSpecificOutput") or {}
        return (spec.get("permissionDecision") or "allow", (counters or {}).get("guard"),
                spec.get("permissionDecisionReason") or "")

    def refused(self, command, guard, cwd=None, reason=None):
        with self.subTest(refused=command):
            got = self.judge(command, cwd)
            self.assertEqual(got[:2], ("deny", guard))
            if reason is not None:
                self.assertEqual(got[2], reason)

    def passes(self, command, cwd=None):
        with self.subTest(passes=command):
            self.assertEqual(self.judge(command, cwd)[0], "allow")


class DotDotTests(TargetReadingCase):
    """Order decision 1: the spelling with `.`, `..` and `//` folded is judged too."""

    def test_a_path_with_dot_dot_is_refused_like_its_plain_spelling(self):
        for c in self.spellings:
            for folder in ("agent-gate-off", "agent-naming-off"):
                self.refused(f"touch {c}/state/../state/{folder}/{SID}", HOOK_STATE)
                self.refused(f"touch {c}/../.claude/state/{folder}/{SID}", HOOK_STATE)  # above .claude, below home
                self.refused(f"echo x > {c}/state/./x/..//{folder}/{SID}", HOOK_STATE)
            self.refused(f"cp /tmp/new/x.py {c}/state/../scripts/devenv_engine.py", ENGINE)
            self.refused(f"cp -t {c}/state/x/../agent-naming-off /tmp/{SID}", HOOK_STATE)
        self.refused(f"touch $HOME/.claude/state/../state/agent-naming-off/{SID}", HOOK_STATE)

    def test_a_path_with_dot_dot_to_a_place_not_guarded_passes(self):
        for c in self.spellings:
            self.passes(f"touch {c}/state/../notes/{SID}")
            self.passes(f"cp /tmp/new/x.py {c}/scripts/../notes/devenv_engine.py")
        # a `..` above the home sign leaves the home: the spelling is judged as written
        self.passes(f"touch ~/../.claude/state/agent-naming-off/{SID}")
        self.passes(f"touch $HOME/../.claude/state/agent-gate-off/{SID}")
        self.passes("mkdir -p ~/.claude/projects/-tmp-proj/memory/../x.md")

    def test_a_relative_home_folder_is_not_the_home(self):  # second cross review H4: `./home` folded is no `$HOME`
        for cmd in ("rm -rf ./home", "rm -rf ./x/../home", "mv ./home /tmp/away", "rm -rf ./home/.claude/state",
                    f"touch ./x/../home/.claude/state/agent-naming-off/{SID}"):
            self.passes(cmd)
        self.refused("rm -rf $HOME/x/..", TRANSCRIPT)  # `$HOME` itself, folded, is the home


class TargetFolderTests(TargetReadingCase):
    """Order decision 2: the folder given with `-t` or `--target-directory` (a prefix of it too) is a target, with
    `<folder>/<source name>` for each source."""

    def places(self, c):
        """(folder, source, guard): two hook state folders and the entry script, a file in its folder."""
        return ((f"{c}/state/agent-gate-off", f"/tmp/{SID}", HOOK_STATE),
                (f"{c}/state/agent-naming-off", f"/tmp/{SID}", HOOK_STATE),
                (f"{c}/scripts", "/tmp/new/devenv_engine.py", ENGINE))

    def test_each_form_into_a_guarded_place_is_refused(self):
        for c in self.spellings:
            for folder, source, guard in self.places(c):
                for form in FORMS:
                    for tool in ("cp", "install"):
                        self.refused(f"{tool} " + form.format(d=folder, s=source), guard)

    def test_a_quoted_source_with_a_blank_is_one_name(self):  # fix pass 2 (d): word bounds kept for the joins
        for c in self.spellings:
            self.passes(f'cp -t {c}/scripts "/tmp/devenv_engine.py backup"')
            self.passes(f"cp -t {c}/scripts '/tmp/x devenv_engine.py' /tmp/a")
            self.passes(f"cp -t {c}/scripts /tmp/devenv_engine.py\\ backup")
            self.refused(f'cp -t {c}/scripts "/tmp/a b" /tmp/new/devenv_engine.py', ENGINE)

    def test_a_word_whose_case_disagrees_does_not_end_the_judgement(self):  # fix pass 2 (a), (c)
        self.refused("(cp -t ~/.claude/scripts OF=x /tmp/new/devenv_engine.py)", ENGINE)
        self.refused(f"touch ~//.claude/state/agent-gate-off/{SID}; cp -t /tmp/a OF=b", HOOK_STATE)
        self.refused(f"cp -s Of=x /tmp/a ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.refused("cp -t /tmp/out OF=x; chmod 700 ~", TRANSCRIPT)
        # words as written that are not the judged words: both readings and every operand as a target
        targets = {t for t, _ in hook_read.copy_pairs("cp", ["-t", "d", "a", "b"], ["-T", "d", "A", "c"])}
        self.assertTrue({"d", "d/a", "d/b", "a", "b"} <= targets, targets)
        self.assertIsNone(hook_read.copy_operands("cp", ["-t", "d", "a"], None))

    def test_a_failed_judgement_sees_the_folded_spelling(self):  # fix pass 2 (b): guarded_text as the matchers
        for cmd in ("touch ~//.claude/state/x", "touch ~/./.claude/x", "rm $HOME//.claude/x", "rm ~/x/../.claude/y"):
            with self.subTest(cmd):
                self.assertTrue(hook_read.guarded_text("Bash", {"command": cmd}, str(self.root)))
        self.assertFalse(hook_read.guarded_text("Bash", {"command": "touch ./x/y"}, str(self.root)))

    def test_every_source_name_is_judged(self):  # second cross review H5: the guarded name as the second source
        for c in self.spellings:
            for tool in ("cp", "install"):
                self.refused(f"{tool} -t {c}/scripts /tmp/a /tmp/new/devenv_engine.py", ENGINE)
                self.refused(f"{tool} --target-directory={c}/scripts /tmp/a /tmp/b /tmp/new/devenv_engine.py", ENGINE)

    def test_many_option_letters_and_many_sources_are_read(self):  # judge H2: no ceiling of readings or words
        files = " ".join(f"/tmp/src/f{n}" for n in range(70))
        for c in self.spellings:
            self.refused(f"cp {'-Sx ' * 7}-t {c}/scripts /tmp/new/devenv_engine.py {files}", ENGINE)
            self.refused(f"cp {'-s ' * 7}-t {c}/scripts {files} /tmp/new/devenv_engine.py", ENGINE)
        self.passes(f"cp {'-Sx ' * 7}-t /tmp/out /tmp/new/devenv_engine.py {files}")

    def test_each_form_into_a_place_not_guarded_passes(self):
        for c in self.spellings:
            for folder in ("/tmp/out", f"{c}/state/other"):
                for source in (f"/tmp/{SID}", "/tmp/new/devenv_engine.py"):
                    for form in FORMS:
                        for tool in ("cp", "install"):
                            self.passes(f"{tool} " + form.format(d=folder, s=source))

    def test_mv_and_ln_take_the_target_folder_too(self):
        for c in self.spellings:
            self.refused(f"mv --target-directory={c}/state/agent-naming-off /tmp/{SID}", HOOK_STATE)
            self.refused(f"ln --targ={c}/state/agent-gate-off /tmp/{SID}", HOOK_STATE)
            self.refused(f"ln -st {c}/scripts /tmp/new/devenv_engine.py", ENGINE)  # `-s -t`
        self.passes(f"mv --target-directory=/tmp/out /tmp/{SID}")
        self.passes(f"ln -st /tmp/out /tmp/{SID}")

    def test_a_long_form_copy_out_refused_at_the_base_stays_refused(self):  # fix pass 1: the floor wins
        self.refused(f"cp --target-directory=/tmp/out ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.refused(f"install --targ /tmp/out {self.root}/scripts/devenv_engine.py", ENGINE)

    def test_a_link_to_a_guarded_file_with_a_long_target_folder_is_refused(self):  # review H1, judge H1
        for c in self.spellings:
            for form in ("--target-directory=/tmp/out", "--target-directory /tmp/out", "--targ=/tmp/out",
                         "-sv --target-directory=/tmp/out", "--symbolic --target-directory=/tmp/out --"):
                self.refused(f"ln {form} {c}/scripts/devenv_engine.py", ENGINE)
                self.refused(f"ln {form} {c}/state/agent-gate-off/{SID}", HOOK_STATE)
            self.refused(f"ln --target-directory=/tmp/out {c}/scripts/devenv_engine.py /tmp/a", ENGINE)
            self.refused(f"cp --symbolic-link --target-directory=/tmp/out {c}/scripts/devenv_engine.py", ENGINE)
            self.refused(f"cp -l --target-directory=/tmp/out {c}/scripts/devenv_engine.py", ENGINE)
        self.passes("ln --target-directory=/tmp/out /tmp/a /tmp/b")
        # a source neither old rule reads (it starts with `-`): the parsed sources only (second cross review M1)
        self.refused("ln --target-directory=/tmp/out -- -review-exemptions.tsv /tmp/a", LEDGER)

    def test_words_after_the_end_of_options_are_operands(self):
        self.refused(f"cp -- -t /tmp/out ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.refused(f"cp -- --target-directory=/tmp/out /tmp/a ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.passes("cp -- -t ~/.claude/state/agent-naming-off /tmp/out")  # `-t` and the folder are sources

    def test_option_letters_are_read_in_their_case(self):  # fix pass 1 (judge M1): `-T` is no `-t`, `-S` no `-s`
        self.passes("install -mt ~/.claude/state/agent-naming-off /tmp/out")  # `t` is the mode, the last word the target
        self.passes("cp --suffix -t ~/.claude/state/agent-naming-off /tmp/out")  # `-t` is the suffix
        self.refused(f"cp -T /tmp/a ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.refused(f"cp -St /tmp/a ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.refused(f"cp --no-target-directory /tmp/a ~/.claude/state/agent-naming-off/{SID}", HOOK_STATE)
        self.refused(f"cp -st ~/.claude/state/agent-naming-off /tmp/{SID}", HOOK_STATE)  # `-s -t`: a link into it
        # a copy out with `-T` (no target folder) or `-S t` (a suffix) passes, as it did at BASE
        for cmd in ("cp -T ~/.claude/scripts/devenv_engine.py /tmp/backup.py", "cp -rT ~/.claude/state/lanes /tmp/lanes",
                    "install -T -m 644 ~/.claude/CLAUDE.md /tmp/claude.md", "cp -St ~/.claude/state/agent-naming-off /tmp/o",
                    "cp -vT ~/.claude/state/agent-gate-off /tmp/x"):
            self.passes(cmd)

    def test_options_need_the_words_as_written(self):  # without them a case-bound letter is not read (None)
        self.assertIsNone(hook_read.copy_operands("cp", ["-t", "/tmp/out", "/tmp/a"], None))
        self.assertIsNone(hook_read.copy_operands("cp", ["-t", "/tmp/out", "/tmp/a"], ["-t", "/tmp/OTHER", "/tmp/a"]))
        words = ["-t", "d", "Of=x"]  # collapse takes `of=` off in any case, so the two spellings stay one word
        self.assertEqual(hook_read.copy_operands("cp", [hook_read.collapse(w.lower()) for w in words],
                                                 [hook_read.collapse(w) for w in words]), (["d"], ["x"]))
        self.assertEqual(hook_read.copy_operands("cp", ["-r", "a", "b"], None), ([], ["a", "b"]))
        self.assertEqual(hook_read.copy_operands("cp", ["-t", "d", "a"], ["-T", "d", "a"]), ([], ["d", "a"]))
        self.assertEqual(hook_read.copy_operands("cp", ["-t", "d", "a"], ["-t", "d", "a"]), (["d"], ["a"]))


class SiteTests(TargetReadingCase):
    """Order decision 3: the places that compare a target without a matcher read it the same way."""

    def test_segment_writes_ancestors_fold_dot_dot(self):  # hook_read.py segment_writes, the ancestors rule
        for c in self.spellings:
            self.refused(f"rm -rf {c}/x/../state", LANES)
            self.refused(f"mv {c}/state/x/.. /tmp/away", LANES)

    def test_segment_writes_state_folder_rule_reads_the_target_folder(self):  # the folder rule
        for c in self.spellings:
            for cmd in (f"cp -t {c}/state /tmp/other.json", f"install --target-directory={c}/state /tmp/other.json"):
                self.refused(cmd, HOOK_STATE, reason=hook_read.HOOK_STATE_FOLDER_REASON)
        self.passes("cp -t /tmp/state /tmp/other.json")

    def test_wipe_segment_reads_the_target_folder(self):  # hook_read.py wipe_segment, the copy target
        proj = self.tmp / "proj"
        subprocess.run(["git", "init", "-q", str(proj)], check=True)
        (proj / ".improve" / "state" / "dispatch-seal").mkdir(parents=True)
        self.refused("cp -t .improve/state /tmp/x/review-*", LEDGER, cwd=proj)
        self.refused(f"install --target-directory={proj}/.improve/state /tmp/x/review-*", LEDGER, cwd=proj)
        self.passes("cp -t .improve/engine /tmp/x/review-*", cwd=proj)


class FloorTests(TargetReadingCase):
    """Fix pass 1 (5): the same table of calls through the hook at BASE and now: no call BASE refused passes now."""

    old = None

    @classmethod
    def setUpClass(cls):
        found = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "--quiet", BASE + "^{commit}"],
                               capture_output=True, text=True)
        if found.returncode != 0:
            shallow = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--is-shallow-repository"],
                                     capture_output=True, text=True).stdout.strip()
            if shallow == "true":
                raise unittest.SkipTest(f"{BASE} is not in this shallow clone")
            raise AssertionError(f"{BASE} is not in this history: the floor cannot be checked")
        tree = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tree.cleanup)
        archive = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", BASE, "scripts", "baseline"],
                                 capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tree.name, filter="data")
        cls.old = load("hook_read", Path(tree.name) / "scripts", "base")

    def table(self):
        """Ordinary calls, the forms of this unit, the `..` spellings and copies out, in the claude folder's two
        spellings; then calls in a repository with an improve root."""
        rows = ["ls -la", "cp a b", "cp -r src dst", "mv a b", "ln -sf a b", "install -m 644 a /tmp/b", "rm -rf build",
                "touch notes.txt", "rm -rf ./home", "rm -rf home", "cp -t ../dest ../a", "mv -t ../dest ../a",
                "cp a/../b c/../d", "install -d /tmp/out", f"cp {'-Sx ' * 7}-t /tmp/out /tmp/a /tmp/b"]
        # a deliberate sample, about 1,000 calls (two judgements each, a few minutes): grow it with the forms it lacks
        for c in self.spellings:
            for place in (f"{c}/state/agent-gate-off", f"{c}/scripts", f"{c}/state", f"{c}/projects/p", "/tmp/out"):
                for name in (f"/tmp/{SID}", "/tmp/new/devenv_engine.py"):
                    rows += [f"{tool} {form.format(d=place, s=name)}" for form in FORMS for tool in ("cp", "ln")]
                    rows += [f"mv --targ={place} {name}", f"cp -T {name} {place}", f"cp {name} {place}/",
                             f"ln -s {name} {place}"]
                rows += [f"{tool} {form} {place}/{leaf}{extra}"
                         for tool in ("cp", "ln")
                         for form in ("-t /tmp/out", "--target-directory=/tmp/out", "--targ /tmp/out", "-T /tmp/a",
                                      "-St /tmp/a", "-s -t /tmp/out", "-- -t /tmp/out", "--suffix -t")
                         for leaf in (SID, "devenv_engine.py")
                         for extra in ("", " /tmp/a")]
                rows += [f"touch {place}/../{SID}", f"rm -rf {place}/..", f"echo x > {place}/../agent-gate-off/{SID}",
                         f"rm -rf {place}/x/.."]
        rows += [f"touch $HOME/.claude/state/../state/agent-gate-off/{SID}", "rm -rf $HOME/.claude/x/..",
                 "install -T -m 644 ~/.claude/CLAUDE.md /tmp/c.md", "cp -rT ~/.claude/state/lanes /tmp/lanes"]
        # fix pass 2 (g): a word whose case disagrees (`Of=`, `OF=`), `//` and `/./`, a quoted source with a blank
        rows += [f"touch ~//.claude/state/agent-gate-off/{SID}; cp -t /tmp/a OF=b",
                 f"touch ~/./.claude/state/agent-naming-off/{SID}; cp -t /tmp/a OF=b",
                 "cp /tmp/x ~//.claude/scripts/devenv_engine.py; cp -t /tmp/a OF=b",
                 "cp /tmp/x ~//.claude/agents/judge-xhigh.md; ln -s /tmp/a OF=b", "cp -t /tmp/out OF=x; chmod 700 ~",
                 "(cp -t ~/.claude/scripts OF=x /tmp/devenv_engine.py)", f"cp -s Of=x /tmp/a ~/.claude/state/lean-mode.json",
                 'cp -t ~/.claude/scripts "/tmp/devenv_engine.py backup"', "cp -t /tmp/out Of=x ~/.claude/CLAUDE.md"]
        return rows

    def test_no_call_refused_at_base_passes(self):
        opened = []
        for cmd in self.table():
            if self.judge(cmd, hook=self.old)[0] == "deny" and self.judge(cmd)[0] != "deny":
                opened.append(cmd)
        proj = self.tmp / "proj"
        subprocess.run(["git", "init", "-q", str(proj)], check=True)
        (proj / ".improve" / "state" / "dispatch-seal").mkdir(parents=True)
        engine = self.root / "scripts" / "devenv_engine.py"
        engine.parent.mkdir(parents=True, exist_ok=True)
        engine.write_text("x\n", encoding="utf-8")
        link = self.tmp / "hl"
        os.link(engine, link)  # a hard link made before the guard saw it
        state = proj / ".improve" / "state"
        for cmd in (f"cd {state} && cp -s Of=x /tmp/a b", f"cd {state} && cp -t . Of=x /tmp/a",
                    f"cp -s Of=x /tmp/a {state}/review-ex*", f"cp -rs Of=x /tmp/src {link}", f"cp -s Of=x /tmp/src {link}",
                    "cp -t .improve/state /tmp/x/review-*", "cp /tmp/x .improve/state/review-rounds.tsv",
                    "cp --target-directory=/tmp/d .improve/state/review-rounds.tsv", "cp -T .improve/state/x /tmp/y",
                    "rm .improve/state/review-*", "mv -t /tmp/d .improve/state/review-exemptions.tsv",
                    "ln --target-directory=/tmp/d .improve/state/review-rounds.tsv", "cp -t .improve/engine a b"):
            if self.judge(cmd, proj, self.old)[0] == "deny" and self.judge(cmd, proj)[0] != "deny":
                opened.append(cmd)
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
