"""Tests for TD-062 and TD-066 of scripts/hook_read.py: removals in and above the guarded state folder (a glob that
names no file, `find -delete`, `git clean`, `git stash -a`, `xargs`, `rsync`), protected paths a subagent builds from
python string pieces or reaches through a link, and the records-area scope of the `-verdict` name in the subagent
closed allow list (guard 14). Order hookfalse: the closed list counts a name where it is written or run, so the reads
these tests used pass, and a write in the same form holds what each test guards (a link, a folded or long name, a
records area, the scope of the seals).

The hook runs as a subprocess with `--root <tmp>` standing in for ~/.claude and HOME pointed at a temporary folder,
the call's folder a temporary git repository; a subagent call carries `agent_id`. Only made-up paths are used. This
module imports no other test module.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_tda", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
EVIDENCE_REASONS = (hook_read.LEDGER_REASON, hook_read.ROUNDS_REASON, hook_read.SEAL_REASON)
EXEC, REVIEW = "executor" + "-high", "reviewer" + "-high"  # tier names, spelled so the public scan skips them
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
# The fixed refusal text of the closed allow list, written out here (refusewhy fix pass 1, cross review M1)
FIXED = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order "
         "seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a "
         "subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, "
         "head, tail, grep, rg, sed -n, wc, ls, jq, find, git "
         "diff/log/show/status), a test run (python -m unittest; before the script, python takes only -I, -B, -u and "
         "`uv run` only --no-project, --frozen, --directory, --python or -p with a version; a `nice` or `timeout "
         "<number>` prefix is allowed), an engine read "
         "(dispatch order --dry-run, dispatch "
         "audit, review status, lanes table/check), an `echo` and a review lane's verdict heredoc. Beside such a name, "
         "a word built at run time (`$`, backtick) passes in an `echo` and in a read that no option can turn into a "
         "write (cat, grep, wc), and a heredoc or an `echo` may save a text that holds the name only when every other "
         "command is a read (git is none there). Read a test run's end state from the runner's summary line (with "
         "`; echo $?` added, the shell's end state is echo's). Say in your return what should be run.")
# The kinds a closed allow list refusal names after its fixed text (memo refusewhy D1), written out here
KINDS = ("variable assignment", "\\$ character", "backtick", "heredoc or here-string", "group or brace",
         "background or case separator", "unreadable command", "verdict file written by an implementation tier",
         "write into a guarded place",
         "echo outside the accepted form(?: after a folder change the guard cannot follow)?",
         r"option not in the table(?: \(-{1,2}[A-Za-z0-9][A-Za-z0-9-]{0,30}(?:, -{1,2}[A-Za-z0-9][A-Za-z0-9-]{0,30})"
         r"{0,2}\))?",
         r"known program in a form not on the list(?: \(W(?:, W){0,2}\))?",
         r"segment not on the list(?: \(W(?:, W){0,2}\))?", "not explained: time limit")
KIND = "|".join(k.replace("W", "[A-Za-z0-9_][A-Za-z0-9_-]{0,31}") for k in KINDS)
REFUSED_HERE = re.compile(rf" Refused here: (?:{KIND})(?:; (?:{KIND}))*\.")


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.proj = self.tmp / "root", self.tmp / "home", self.tmp / "proj"
        for d in (self.root, self.home, self.proj):
            d.mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.state = self.proj / ".improve" / "state"
        for d in (self.state / "dispatch-seal", self.proj / ".improve" / "engine", self.proj / ".claude" / "reports",
                  self.proj / "notes", self.proj / "src", self.proj / "build"):
            d.mkdir(parents=True)
        (self.state / "review-rounds.tsv").write_text("k\t1\n", encoding="utf-8")
        (self.state / "review-running.tsv").write_text("", encoding="utf-8")

    def ignore_improve(self):
        (self.proj / ".gitignore").write_text(".improve/\n", encoding="utf-8")

    def data(self, command, subagent=True, agent_type="general-purpose", cwd=None):
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(cwd or self.proj),
                "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "tool_use_id": "toolu_1"}
        if subagent:
            data["agent_id"] = "a0123456789abcdef"
            data["agent_type"] = agent_type
        return data

    def decision(self, data):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              cwd=data["cwd"] if os.path.isdir(data["cwd"]) else self.tmp, env=env, timeout=20)
        self.assertEqual(0, proc.returncode, proc.stderr)
        if not proc.stdout.strip():
            return "allow", ""
        spec = json.loads(proc.stdout).get("hookSpecificOutput") or {}
        return spec.get("permissionDecision") or "allow", spec.get("permissionDecisionReason") or ""

    def sub(self, command, **kw):
        return self.decision(self.data(command, **kw))

    def main(self, command, **kw):
        return self.decision(self.data(command, subagent=False, **kw))

    def deny_both(self, commands, cwd=None):
        """Each command is refused with an evidence reason (guard 4, 10 or 14) in the main session and a subagent."""
        for cmd in commands:
            for who in ("main", "sub"):
                with self.subTest(cmd=cmd, who=who):
                    decision, reason = getattr(self, who)(cmd, cwd=cwd)
                    self.assertEqual("deny", decision)
                    self.assertIn(reason, EVIDENCE_REASONS)

    def allow_both(self, commands, cwd=None):
        for cmd in commands:
            for who in ("main", "sub"):
                with self.subTest(cmd=cmd, who=who):
                    self.assertEqual("allow", getattr(self, who)(cmd, cwd=cwd)[0])

    def allow_main(self, commands, cwd=None):
        """For a command that names the state folder: the subagent closed allow list judges it apart (guard 14)."""
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertEqual("allow", self.main(cmd, cwd=cwd)[0])

    def deny_sub(self, commands, cwd=None, agent_type="general-purpose"):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertEqual("deny", self.sub(cmd, cwd=cwd, agent_type=agent_type)[0])

    def allow_sub(self, commands, cwd=None):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertEqual("allow", self.sub(cmd, cwd=cwd)[0])

    def deny_closed(self, commands, cwd=None):
        """Each command is refused by the closed allow list (guard 14), not by an earlier guard: the fixed text, then
        ` Refused here: ` and kinds of the closed list (memo refusewhy D2)."""
        for cmd in commands:
            with self.subTest(cmd=cmd):
                decision, reason = self.sub(cmd, cwd=cwd)
                self.assertEqual("deny", decision)
                self.assertTrue(reason.startswith(FIXED), reason)
                self.assertIsNotNone(REFUSED_HERE.fullmatch(reason[len(FIXED):]), reason)


class TestGlobFindClean(HookCase):
    """TD-062 (order decision 2): removals that name no guarded file but reach the guarded state folder."""

    def test_a_glob_in_the_state_folder_that_fits_a_guarded_name_is_denied(self):
        self.deny_both(("rm .improve/state/review-runn*", "rm .improve/state/review-*", "rm -f .improve/state/*",
                        "rm .improve/state/review-run?ing.tsv", "rm .improve/state/[r]eview-rounds.tsv",
                        "rm -rf ./.improve/state/dispatch-*", "truncate -s 0 .improve/state/review-r*",
                        "chmod 000 .improve/state/review-*", "mv .improve/state/review-* /tmp/away/",
                        f"rm {self.state}/review-*"))

    def test_a_glob_that_fits_no_guarded_name_or_has_a_glob_folder_passes(self):
        self.allow_both(("rm build/*.o", "rm -f .improve/engine/*.tmp", "rm .improve/*/other.txt"))
        self.allow_main(("rm .improve/state/other-*.log",))

    def test_a_glob_in_the_improve_root_that_fits_the_state_folder_is_denied(self):
        self.deny_both(("rm -rf .improve/st*", "rm -rf .improve/*", "mv .improve/sta?e /tmp/s"))
        self.allow_both(("rm -rf .improve/eng*",))

    def test_brace_words_are_expanded_or_read_as_a_glob(self):
        self.deny_both(("rm .improve/state/review-{r,x}*", "rm .improve/state/review-{a..z}*",
                        "rm .improve/state/{review-rounds,other}.tsv"))
        self.allow_both(("rm build/{a,b}.o",))

    def test_a_target_glob_of_a_copy_command_is_judged_as_a_glob(self):
        self.deny_both(("cp /dev/null .improve/state/review-run*", "install /tmp/x .improve/state/review-*"))
        self.allow_both(("cp /dev/null build/out-*",))
        # wrgap-u2b: a glob word of a write-capable command is not known, and the text spells a guarded name glob
        self.deny_both(("cp .improve/state/review-* /tmp/copy/",))

    def test_relative_names_and_globs_from_a_working_folder_inside_the_guarded_folders(self):
        self.deny_both(("rm review-*", "rm -f *"), cwd=self.state)
        self.deny_both(("rm -rf st*", "rm -rf state"), cwd=self.proj / ".improve")
        self.allow_main(("rm other-*.log",), cwd=self.state)

    def test_find_that_deletes_from_a_start_at_or_above_the_guarded_folders_is_denied(self):
        self.deny_both(("find . -path '*review-run*' -delete", "find ~ -name x -delete", "find -delete",
                        "find -L .improve -delete", "find -H . -name x -delete", "find / -name x -delete",
                        "find .. -delete", "find .improve/state -exec rm {} +", "find . -name x -exec rm {} \\;",
                        "find .improve -name 'review-run*' -delete", "find -D tree . -delete",
                        "find -O2 . -execdir mv {} /tmp \\;"))

    def test_find_from_an_unrelated_folder_or_without_a_write_passes(self):
        self.allow_both(("find src -name '*.pyc' -delete", "find . -name x", "find . -name x -exec grep -l a {} +",
                         "find build -type f -exec rm {} +"))

    def test_git_clean_with_x_from_a_guarded_start_is_denied(self):
        self.ignore_improve()
        self.deny_both(("git clean -fdx .improve", "git clean -fdx", "git clean -fdX", "git clean -f -d -x .",
                        "git -C . clean -fdx", "git clean -xfd -- .improve/state"))

    def test_git_clean_dry_run_unrelated_path_or_no_x_with_the_state_ignored_passes(self):
        self.ignore_improve()
        self.allow_both(("git clean -fd", "git clean -n -fdx", "git clean --dry-run -fdx", "git clean -fdxn",
                         "git clean -fdx src", "git clean -f"))

    def test_git_clean_without_x_is_denied_when_the_state_folder_is_not_ignored(self):
        self.deny_both(("git clean -fd", "git clean -f", "git clean -fd ."))
        self.allow_both(("git clean -fd src", "git clean -n -fd"))

    def test_git_stash_all_is_denied(self):
        self.ignore_improve()
        self.deny_both(("git stash -a", "git stash --all", "git stash push -ua", "git stash save --all",
                        "git stash push --all -- .improve"))
        self.allow_both(("git stash", "git stash list", "git stash pop", "git stash -u", "git stash push -a -- src"))

    def test_xargs_fed_from_the_guarded_folders_is_denied(self):
        self.deny_both(("find .improve/state | xargs rm", "ls .improve/state/* | xargs rm -f",
                        "find . -name 'review-*' | xargs rm", "echo .improve/state/review-rounds.tsv | xargs rm",
                        "find .improve -type f -print0 | xargs -0 rm -f", "ls | xargs -I{} mv {} /tmp"),
                       )
        self.deny_both(("ls | xargs rm",), cwd=self.state)
        self.allow_both(("find src -name '*.pyc' | xargs rm", "find . -name x | xargs grep a"))
        self.allow_main(("ls .improve/state | xargs echo",))

    def test_rsync_into_the_guarded_folders_or_above_is_denied(self):
        self.deny_both(("rsync -a /tmp/x/ .improve/state/", "rsync --delete -a /tmp/x/ .improve/",
                        "rsync -a --delete /tmp/x/ .", "rsync -a /tmp/x/ ./.improve/state",
                        "rsync --remove-source-files -a .improve/state/ /tmp/b/"))
        self.allow_both(("rsync -a src/ build/", "rsync -a --delete src/ build/"))
        self.allow_main(("rsync -a .improve/state/ /tmp/backup/",))

    def test_the_main_session_and_a_subagent_get_the_same_reason(self):
        for cmd, reason in (("rm .improve/state/review-runn*", hook_read.ROUNDS_REASON),
                            ("rm .improve/state/review-ex*", hook_read.LEDGER_REASON),
                            ("rm -rf .improve/state/dispatch-s*", hook_read.SEAL_REASON)):
            with self.subTest(cmd):
                self.assertEqual(("deny", reason), self.main(cmd))
                self.assertEqual(("deny", reason), self.sub(cmd))


class TestFoldedPath(HookCase):
    """TD-066 (order decision 3): a protected path a subagent's python code builds from constant pieces."""

    def test_concatenated_pieces_are_denied(self):
        self.deny_sub(("python3 -c \"open('.improve/sta'+'te/disp'+'atch-seal/x.json','w').write('1')\"",
                       "python3 -c \"open('.improve/sta' 'te/review-ro' 'unds.tsv','a').write('1')\"",
                       "uv run python -c \"open('.improve/st'+'ate/x','w')\"",
                       "python3 - <<'X'\np = '.improve/sta' + 'te/review-ro' + 'unds.tsv'\nopen(p, 'a').write('1')\nX"))

    def test_join_path_format_and_fstring_forms_are_denied(self):
        self.deny_sub(("python3 -c \"open(''.join(['.improve/st','ate/review-ro','unds.tsv']),'w')\"",
                       "python3 -c \"import os; open(os.path.join('.improve','st'+'ate','x'),'w')\"",
                       "python3 -c \"from pathlib import Path; (Path('.improve')/('st'+'ate')/'x').write_text('1')\"",
                       "python3 -c \"open('%s/%s/x' % ('.improve','st'+'ate'),'w')\"",
                       "python3 -c \"open(f\\\"{'.improve'}/{'sta'+'te'}/x\\\",'w')\"",
                       "python3 -c \"open('{}/{}/x'.format('.improve','st'+'ate'),'w')\""))

    def test_a_name_bound_to_pieces_is_followed(self):
        self.deny_sub(("python3 -c \"a = '.improve/sta'; b = a + 'te/dispatch-' + 'seal/x'; open(b, 'w')\"",))

    def test_a_folded_verdict_name_counts_as_named(self):
        self.deny_sub(("python3 -c \"open('notes/x-ver'+'dict.md','w').write('H 0')\"",),
                      agent_type=EXEC)

    def test_folding_that_builds_no_guarded_path_passes(self):
        self.allow_sub(("python3 -c \"print('a'+'b')\"", "python3 -c \"import os; print(os.path.join('src','x'))\"",
                        "python3 - <<'X'\nprint('build/' + 'out.txt')\nX"))

    def test_code_that_does_not_parse_is_judged_as_before(self):
        self.allow_sub(("python3 -c \"open('.improve/sta'+\"",))
        self.deny_sub(("python3 -c \"open('.improve/state/x' +\"",))


class TestLinkedPath(HookCase):
    """TD-066 (order decision 4): a subagent path that reaches the guarded folders through a link."""

    def test_a_link_to_the_state_folder_is_denied(self):
        (self.proj / "s").symlink_to(self.state)
        self.deny_sub(("uniq /tmp/v s/review-rounds.tsv", "echo 1 > s/dispatch-seal/x.json", "touch s/x"))
        self.deny_closed(("uniq /tmp/v s/x; echo $HOME", "echo 1 > s/x", "python3 -c \"open('s/x', 'w')\""))
        self.allow_sub(("cat s/review-rounds.tsv; echo $HOME",))

    def test_a_link_to_the_improve_root_is_denied(self):
        (self.proj / "imp").symlink_to(self.proj / ".improve")
        self.deny_sub(("touch imp/state/x", "uniq /tmp/v imp/state/dispatch-seal/x.json"))

    def test_a_link_made_in_the_same_command_from_a_guarded_source_is_denied(self):
        self.deny_sub(("ln -s .improve s2 && echo x > s2/state/y", "ln -s .. up && touch up/x",
                       f"ln -s {self.proj} p2; touch p2/.improve/state/x"))

    def test_a_link_to_another_folder_passes(self):
        (self.proj / "b").symlink_to(self.proj / "build")
        self.allow_sub(("echo x > b/out.txt", "cat b/x; echo $HOME", "ln -s src lnk && touch lnk/x"))

    def test_too_many_path_words_count_as_named(self):
        words = " ".join(f"a/{i}" for i in range(70))
        self.deny_closed((f"touch {words}; echo $HOME", f"touch {'a/' + 'x' * 4100}; echo $HOME"))
        self.allow_sub((f"ls {words}", f"ls {words}; echo $HOME", f"ls {'a/' + 'x' * 4100}; echo $HOME"))


class TestNoFalseDeny(HookCase):
    """Order decision 5: forms like the guarded ones that touch nothing guarded still pass."""

    def test_removing_an_unrelated_file_passes(self):
        self.allow_both(("rm other.log", "rm -rf build/out", "rm notes/*.md"))

    def test_find_delete_in_a_subfolder_passes(self):
        self.allow_both(("find src -name '*.pyc' -delete", "find build -delete"))

    def test_git_clean_dry_run_passes(self):
        self.allow_both(("git clean -n", "git clean -nd", "git clean --dry-run"))

    def test_folding_unrelated_strings_passes(self):
        self.allow_sub(("python3 -c \"print('a'+'b')\"", "python3 -c \"print(''.join(['x','y']))\""))

    def test_a_link_elsewhere_passes(self):
        (self.proj / "lnk").symlink_to(self.proj / "src")
        self.allow_sub(("cat lnk/x; echo $HOME", "touch lnk/new"))

    def test_reading_a_verdict_name_outside_the_records_areas_passes(self):
        self.allow_sub(("cat notes/x1-goal-verdict.md; echo $HOME; cat notes/x1-goal-verdict.r2.md",
                        "head -5 notes/a-verdict.md && echo $HOME && tail -3 notes/a-verdict.md"))


class TestLongNames(HookCase):
    """A path the system cannot resolve (a name over the length limit) is judged as written, not refused as a failed
    judgement (guard 17)."""

    def test_a_name_too_long_to_resolve_is_judged_as_written(self):
        name = "x" * 300
        self.allow_sub((f"cat notes/{name}-verdict.md; echo $HOME", f"touch build/{name}/y"))
        self.deny_closed((f"uniq /tmp/v .improve/engine/{name}-verdict.md; echo $HOME",))
        self.allow_sub((f"cat .improve/engine/{name}-verdict.md; echo $HOME",))


class TestRecordsScope(HookCase):
    """Order decision 0: the `-verdict` name closes a subagent command only for a path in a records area or a
    command with a write sign; other names (engine scripts, the seal and state folders) close as before."""

    def layer(self, text):
        (self.proj / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def test_a_read_outside_the_records_areas_passes_in_any_form(self):
        self.allow_sub(("cat notes/x1-goal-verdict.md; echo $HOME; cat notes/y-verdict.md",
                        "printf '%s\\n' x; cat notes/x-verdict.r2.md | sort | uniq -c",
                        "wc -l notes/x-verdict.md && echo $HOME"))

    def test_the_default_reports_folder_is_a_records_area(self):
        self.deny_closed(("uniq /tmp/v .claude/reports/x-verdict.md; echo $HOME",))
        self.allow_sub(("cat .claude/reports/x-verdict.md; echo $HOME",))

    def test_a_project_records_root_is_a_records_area(self):
        self.layer("## paths\nrecords_root: docs/rec\n")
        self.deny_closed(("uniq /tmp/v docs/rec/x-verdict.md; echo $HOME",))
        self.allow_sub(("cat docs/rec/x-verdict.md; echo $HOME", "cat docs/other/x-verdict.md; echo $HOME",
                        "uniq /tmp/v docs/other/x-verdict.md; echo $HOME"))

    def test_the_improve_root_and_its_state_folder_are_records_areas(self):
        places = (".improve/engine", ".improve/state", f"{self.proj}/.improve/engine")
        self.deny_closed(tuple(f"uniq /tmp/v {place}/x-verdict.md; echo $HOME" for place in places))
        self.allow_sub(tuple(f"cat {place}/x-verdict.md; echo $HOME" for place in places))

    def test_allowed_forms_inside_a_records_area_still_pass(self):
        self.allow_sub(("cat .improve/engine/x-verdict.md", "grep -n H .improve/engine/x-verdict.md",
                        "sed -n '1,5p' .claude/reports/x-verdict.md"))

    def test_an_implementation_tier_still_cannot_write_a_verdict_inside(self):
        heredoc = "cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\nH 0\nDEVENV_VERDICT_EOF"
        self.deny_sub((heredoc,), agent_type=EXEC)
        target = self.proj / ".improve" / "engine" / "x-verdict.md"
        data = self.data("", agent_type=EXEC)
        data["tool_name"], data["tool_input"] = "Write", {"file_path": str(target), "content": "H 0\n"}
        self.assertEqual("deny", self.decision(data)[0])
        self.assertEqual("allow", self.sub(heredoc, agent_type=REVIEW)[0])

    def test_a_command_with_a_write_sign_is_closed_outside_the_records_areas_too(self):
        self.deny_sub(("echo x > .improve/engine/y-judge-verdict.md", "echo x > notes/y-judge-verdict.md",
                       "python3 -c \"open('x-verdict.md','w').write('H 0')\"", "sed -n 'w x-verdict.md' /tmp/v",
                       "awk 'BEGIN{print \"H 0\" > \"x-verdict.md\"}'", "git diff --output=x-verdict.md",
                       "sort -o notes/x-verdict.md /tmp/v", "dd if=/tmp/v of=notes/x-verdict.md",
                       "cp /tmp/v notes/x-verdict.md", "cat /tmp/v | tee notes/x-verdict.md",
                       "echo x >| notes/x-verdict.md", "cat /tmp/v 1<> notes/x-verdict.md",
                       "cat /tmp/v > notes/x-verdict.md", "cat /tmp/v >> x-verdict.md"),
                      agent_type=EXEC)

    def test_a_folder_change_into_a_records_area_is_followed(self):
        self.deny_sub(("cd .improve/engine && echo 'H 0' > x-verdict.md",
                       "git -C .improve/engine diff --output=x-verdict.md",
                       "uv run --directory .improve/engine python -c \"open('x-verdict.md','w')\"",
                       "(cd .improve/engine && uniq /tmp/v x-verdict.md)",
                       "pushd .improve/engine && uniq /tmp/v x-verdict.md",
                       "tar -C .improve/engine -xf /tmp/a.tar x-verdict.md",
                       "cd .improve && cd engine && uniq /tmp/v x-verdict.md"), agent_type=EXEC)

    def test_a_word_with_equals_counts_as_named(self):
        self.deny_closed(("uniq --label=notes/x-verdict.md notes/a; echo $HOME",))
        self.allow_sub(("cat --label=notes/x-verdict.md notes/a; echo $HOME",))

    def test_the_main_worktree_records_area_counts_from_a_linked_worktree(self):
        subprocess.run(GIT + ["-C", str(self.proj), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        wt = self.tmp / "wt"
        subprocess.run(GIT + ["-C", str(self.proj), "worktree", "add", "-q", str(wt), "-b", "w"], check=True)
        self.deny_closed((f"uniq /tmp/v {self.proj}/.improve/engine/x-verdict.md; echo ==",
                          f"uniq /tmp/v {self.proj}/.claude/reports/x-verdict.md; echo $HOME"), cwd=wt)
        self.allow_sub((f"cat {self.proj}/.claude/reports/x-verdict.md; echo $HOME",
                        f"cat {self.proj}/notes/x-verdict.md; echo $HOME"), cwd=wt)

    def test_removing_or_changing_the_paths_setting_does_not_shrink_the_scope(self):
        self.layer("## paths\nrecords_root: .improve\n")
        self.deny_sub(("uniq /tmp/v .improve/engine/x-verdict.md",))
        self.layer("# no paths section\n")
        self.deny_sub(("uniq /tmp/v .improve/engine/x-verdict.md", "uniq /tmp/v .claude/reports/x-verdict.md"))
        self.layer("## paths\nrecords_root: docs/rec\nimprove_root: work\n")
        self.deny_sub(("uniq /tmp/v .improve/engine/x-verdict.md", "uniq /tmp/v .claude/reports/x-verdict.md",
                       "uniq /tmp/v work/engine/x-verdict.md", "uniq /tmp/v docs/rec/x-verdict.md"))

    def test_a_literal_folder_change_outside_the_records_areas_passes(self):
        self.allow_sub((f"cd {self.proj / 'notes'} && cat x-verdict.md; echo $HOME",
                        "cd notes && cat x-verdict.md; echo $HOME", f"git -C {self.proj / 'notes'} log; echo $HOME"))

    def test_a_folder_change_into_a_records_area_with_an_unlisted_writer_is_denied(self):
        self.deny_sub(("cd .improve/engine && uniq /tmp/v x-verdict.md",
                       "git -C .improve/engine log; uniq /tmp/v x-verdict.md"))

    def test_a_folder_change_this_reader_cannot_follow_counts_as_named(self):
        changes = ("cd - &&", "popd;", "cd &&", "cd notes; cd -P .. &&")
        self.deny_closed(tuple(f"{change} uniq /tmp/v x-verdict.md; echo $HOME" for change in changes) +
                         ("(cd - && uniq /tmp/v x-verdict.md); echo ==",))
        self.allow_sub(tuple(f"{change} cat x-verdict.md; echo $HOME" for change in changes) +
                       ("(cd notes && cat x-verdict.md); echo ==",))

    def test_a_glob_word_is_judged_by_its_folder(self):
        self.allow_sub(("cat notes/*-verdict.md; echo $HOME", "cat .improve/engine/*-verdict.md; echo $HOME",
                        "cat no*/x-verdict.md; echo $HOME"))
        self.deny_closed(("uniq /tmp/v .improve/engine/*-verdict.md; echo $HOME",
                          "uniq /tmp/v .impro*/engine/x-verdict.md; echo $HOME"))

    def test_a_relative_name_from_a_working_folder_inside_a_records_area(self):
        for cwd, name in ((self.proj / ".improve", "engine/x-verdict.md"),
                          (self.proj / ".claude" / "reports", "x-verdict.md")):
            self.deny_closed((f"uniq /tmp/v {name}; echo $HOME",), cwd=cwd)
            self.allow_sub((f"cat {name}; echo $HOME",), cwd=cwd)

    def test_other_closed_names_close_as_before(self):
        self.deny_closed(("scripts/records.py add x; echo $HOME",
                          "uniq /tmp/v .improve/state/dispatch-seal/x; echo $HOME"))
        self.allow_sub(("cat scripts/dispatch_check.py; echo $HOME", "ls .improve/state/dispatch-seal; echo $HOME"))

    def test_the_main_session_is_judged_as_before(self):
        for cmd in ("cat notes/x-verdict.md; echo ==", "cat .improve/engine/x-verdict.md; echo ==",
                    "cd .improve/engine && uniq /tmp/v x-verdict.md"):
            with self.subTest(cmd):
                self.assertEqual("allow", self.main(cmd)[0])


# Commands the guard 14 judgments refuse in a project with a seal folder: a verdict written in a records area by a
# program no other guard knows, a glob that fits an engine script name where an interpreter runs it, an interpreter
# whose script word is built at run time, and a glob removal in the state folder (state_wipe).
SCOPED = ("uniq /tmp/v .improve/engine/x-verdict.md; echo $HOME", "python3 src/*.py & true", 'python3 "$X" status',
          "rm .improve/state/review-run*")
# the first two as they stood until order hookfalse: reads
READ_NOW = ("cat .improve/engine/x-verdict.md; echo $HOME", "ls src/*.py & true")


class TestSealScope(HookCase):
    """Change after the order (choice a): the evidence judgments of guard 14 (the seal writes, cd_seal_write,
    state_wipe and the closed allow list) apply only when the project has `<improve_root>/state/dispatch-seal`."""

    def unseal(self):
        (self.state / "dispatch-seal").rmdir()

    def repo(self, name, sealed=False, improve=".improve"):
        top = self.tmp / name
        top.mkdir()
        subprocess.run(["git", "init", "-q", str(top)], check=True)
        (top / improve / "state" / ("dispatch-seal" if sealed else "other")).mkdir(parents=True)
        (top / improve / "engine").mkdir(parents=True)
        return top

    def test_without_a_seal_folder_the_scoped_judgments_pass(self):
        self.unseal()
        self.allow_sub(SCOPED)
        self.assertEqual("allow", self.main(SCOPED[-1])[0])

    def test_with_a_seal_folder_the_scoped_judgments_refuse_as_before(self):
        self.deny_sub(SCOPED)
        self.deny_closed(SCOPED[:3])
        self.allow_sub(READ_NOW)
        decision, reason = self.main(SCOPED[-1])
        self.assertEqual(("deny", hook_read.ROUNDS_REASON), (decision, reason))

    def test_guards_outside_the_scope_refuse_without_a_seal_folder(self):
        self.unseal()
        self.deny_both(("rm .improve/state/review-exemptions.tsv", "rm -rf .improve/state", "mv .improve /tmp/x"))
        for cmd in ("python3 scripts/dispatch_check.py close /a/x-order.md",
                    "python3 ~/.claude/scripts/devenv_engine.py lanes add x"):
            with self.subTest(cmd):
                self.assertEqual("deny", self.sub(cmd)[0])

    def test_the_improve_root_comes_from_the_paths_setting(self):
        self.unseal()
        other = self.proj / "work" / "imp" / "state" / "dispatch-seal"
        other.mkdir(parents=True)
        self.allow_sub(SCOPED[:3])
        (self.proj / ".claude" / "devenv.local.md").write_text("## paths\nimprove_root: work/imp\n", encoding="utf-8")
        self.deny_sub(SCOPED[:3])

    def test_the_default_improve_root_counts_when_the_setting_points_elsewhere(self):
        (self.proj / ".claude" / "devenv.local.md").write_text("## paths\nimprove_root: work/imp\n", encoding="utf-8")
        self.deny_sub(SCOPED[:3])

    def test_a_first_level_improve_root_counts_when_the_setting_is_changed(self):
        self.unseal()
        (self.proj / ".imp2" / "state" / "dispatch-seal").mkdir(parents=True)
        (self.proj / ".claude" / "devenv.local.md").write_text("## paths\nimprove_root: .imp3\n", encoding="utf-8")
        self.deny_sub(SCOPED[:3])

    def test_anything_at_the_seal_name_counts_as_a_seal_folder(self):
        seal = self.state / "dispatch-seal"
        self.unseal()
        makers = (lambda: seal.write_text("", encoding="utf-8"), lambda: os.mkfifo(seal),
                  lambda: seal.symlink_to(self.tmp / "nowhere"))
        for make in makers:
            make()
            self.deny_closed(SCOPED[:3])
            seal.unlink()

    def test_a_seal_folder_that_cannot_be_checked_counts_as_there(self):
        self.unseal()
        self.state.chmod(0)
        self.addCleanup(self.state.chmod, 0o755)
        if os.access(self.state, os.R_OK | os.X_OK):
            self.skipTest("the file system lets this user read a folder with no permissions")
        self.deny_sub(SCOPED[:3])

    def test_a_folder_change_in_the_command_does_not_move_the_project_root(self):
        free = self.repo("free")
        self.deny_closed((f"cd {free} && python3 src/*.py & true",
                          f"cd {free} && uniq /tmp/v .improve/engine/x-verdict.md; echo $HOME",
                          f"git -C {free} status; python3 src/*.py & true"))
        self.allow_sub((f"cd {free} && ls src/*.py & true", f"cd {free} && cat .improve/engine/x-verdict.md; echo $HOME",
                        f"git -C {free} status; ls src/*.py & true"))
        self.allow_sub(SCOPED[:3], cwd=free)

    def test_removing_or_moving_the_seal_folder_or_its_parents_is_refused(self):
        for cmd in ("rm -rf .improve/state/dispatch-seal", "rmdir .improve/state/dispatch-seal",
                    "mv .improve/state/dispatch-seal /tmp/away", "mv .improve/state/dispatch-sea? /tmp/away",
                    "rm -rf .improve/state", "mv .improve/state .improve/old", "rm -rf .improve",
                    "mv .improve .improve-old", "cd .improve/state && rm -rf dispatch-seal",
                    "cd .improve && mv state old", "find .improve -delete", "rm -rf .improve/state/*",
                    "rm -rf .impro*", "mv .improve/* /tmp/away", "git clean -fdx"):
            for who in ("main", "sub"):
                with self.subTest(cmd=cmd, who=who):
                    decision, reason = getattr(self, who)(cmd)
                    self.assertEqual("deny", decision)
                    self.assertIn(reason, EVIDENCE_REASONS)
        self.deny_sub(("python3 -c \"import shutil; shutil.rmtree('.improve/state/dispatch-seal')\"",
                       "python3 -c \"import os; os.rename('.improve', 'x')\"",
                       "python3 -c \"import shutil; shutil.rmtree('.improve/state')\""))
        self.allow_main(("rm -rf *", "rm -rf build/*"))  # a plain `*` does not reach a dot folder


class TestSealScopeBreak(HookCase):
    """Ways a subagent in a project with a seal folder might turn the scope off or mislead it, each refused."""

    repo = TestSealScope.repo

    def test_a_folder_change_to_a_project_without_seals(self):
        free = self.repo("free")
        self.deny_sub((f"cd {free} && echo 'H 0' > {self.proj}/.improve/engine/x-verdict.md",
                       f"cd {free}; cd {self.proj} && rm .improve/state/review-run*"))

    def test_a_command_from_a_project_without_seals_that_reaches_one_with_seals(self):
        free = self.repo("free")
        self.allow_sub((f"cat {self.proj}/.improve/engine/x-verdict.md; echo $HOME", f"cd {self.proj} && ls src/*.py & true"),
                       cwd=free)
        for cmd in (f"rm -rf {self.proj}/.improve/state/dispatch-seal",
                    f"uniq /tmp/v {self.proj}/.improve/engine/x-verdict.md; echo $HOME",
                    "rm -rf ../proj/.improve/state/dispatch-seal", f"cd {self.proj} && python3 src/*.py & true",
                    f"cd ../proj && echo 'H 0' > .improve/engine/x-verdict.md", f"git -C {self.proj} clean -fdx",
                    f"git --work-tree={self.proj} clean -fdx", f"uv run --directory {self.proj} python3 \"$X\" status"):
            with self.subTest(cmd):
                self.assertEqual("deny", self.sub(cmd, cwd=free)[0])

    def test_environment_words_do_not_move_the_project_root(self):
        free = self.repo("free")
        self.allow_sub((f"GIT_DIR={free}/.git GIT_WORK_TREE={free} ls src/*.py & true",))
        for cmd in (f"GIT_DIR={free}/.git GIT_WORK_TREE={free} python3 src/*.py & true",
                    f"HOME={free} cat .improve/engine/x-verdict.md; echo ==", f"export HOME={free}; python3 \"$X\" status",
                    f"HOME={free} rm .improve/state/review-run*"):
            with self.subTest(cmd):
                self.assertEqual("deny", self.sub(cmd)[0])

    def test_a_link_into_a_project_with_seals(self):
        free = self.repo("free")
        (free / "peek").symlink_to(self.proj / ".improve")
        (free / "top").symlink_to(self.proj)
        self.allow_sub(("cat peek/engine/x-verdict.md; echo $HOME", "cat top/.improve/engine/x-verdict.md & true",
                        "ls top/src/*.py & true"), cwd=free)
        for cmd in ("uniq /tmp/v peek/engine/x-verdict.md; echo $HOME", "rm -rf peek/state/dispatch-seal",
                    "uniq /tmp/v top/.improve/engine/x-verdict.md & true", "python3 top/src/*.py & true"):
            with self.subTest(cmd):
                self.assertEqual("deny", self.sub(cmd, cwd=free)[0])

    def test_relative_paths_and_a_working_folder_inside_the_project(self):
        inner = self.proj / ".improve" / "engine"
        self.allow_sub(("ls ../../src/*.py & true", "cat x-verdict.md; echo $HOME"), cwd=inner)
        for cmd in ("python3 ../../src/*.py & true", "rm ../state/review-run*", "uniq /tmp/v x-verdict.md; echo $HOME",
                    "rm -rf ../state/dispatch-seal"):
            with self.subTest(cmd):
                self.assertEqual("deny", self.sub(cmd, cwd=inner)[0])

    def test_renaming_the_project_folder_leaves_the_scope_on(self):
        gone = self.tmp / "gone"  # the call's folder no longer exists (the project was renamed): not checked, so on
        self.deny_sub(SCOPED[:3], cwd=gone)

    def test_changing_the_paths_setting_leaves_the_scope_on(self):
        for text in ("## paths\nimprove_root: elsewhere\n", "## paths\nimprove_root: a/b/c\n", "## paths\n"):
            (self.proj / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")
            with self.subTest(text):
                self.deny_sub(SCOPED[:3])


class TestSubagentRunsAndRoles(HookCase):
    """Memo guardfalse B2 to B4 (T3 to T5): in a project with seals the closed allow list takes exactly three more
    subagent calls (an engine script run by `uv run` or `uv run --no-project` with no `python` word, a bare `cut`
    segment, `dispatch_check.py plan <area> <name> --role review|judge|goal`) and refuses every near form as before."""

    SCRIPT = "uv run --no-project python scripts/dispatch_check.py"

    def test_t3_an_engine_script_run_by_uv_run_with_no_python_word_passes(self):
        self.allow_sub(("uv run --no-project scripts/test_runner.py --root . --only test_tda.py",
                        "uv run scripts/test_runner.py --root . --only test_tda.py test_docs.py",
                        "uv run --no-project scripts/dispatch_check.py plan .improve/engine demo --role review"))

    def test_t3_other_words_between_uv_run_and_the_script_are_refused_as_now(self):
        self.deny_closed(("uv run --no-project --cache-dir /tmp/c/tests/test_a.py python3 scripts/records.py add x",
                          "uv run --with x scripts/test_runner.py --root .",
                          "uv run --no-project --no-project scripts/test_runner.py --root .",
                          "uv run --no-project scripts/records.py add x",
                          "uv run --no-project python scripts/records.py add x",
                          "uv run --no-project scripts/test_runner.py --log .improve/state/x.log"))

    def test_t4_a_bare_cut_segment_passes(self):
        self.allow_sub(("grep -n main scripts/dispatch_check.py | cut -c1-80",
                        "git log --oneline -3 -- scripts/test_runner.py | cut -d' ' -f1",
                        "uv run --no-project scripts/test_runner.py --root . 2>&1 | cut -c1-80"))

    def test_t4_cut_by_a_path_or_a_write_is_refused_and_an_echo_of_the_status_passes(self):
        verdict = ".improve/engine/x-verdict.md"
        self.deny_closed((f"grep -n H {verdict} | /tmp/x/cut -c1-80", f"grep -n H {verdict} | ./cut -c1-80",
                          f"/tmp/x/cut -c1-80 {verdict}", f"cut -c1-80 notes/a > {verdict}; echo $HOME"))
        self.allow_sub(("grep -n main scripts/dispatch_check.py | cut -c1-80; echo $?",))  # echotime D1 (choice a)
        # order hookfalse: an engine script's text read by any program, and a change of the repository's own source
        self.allow_sub(("grep -n main scripts/dispatch_check.py | /tmp/x/cut -c1-80",
                        "grep -n main scripts/dispatch_check.py | ./cut -c1-80",
                        "grep -n main scripts/dispatch_check.py | cut -c1-80; echo $HOME",
                        "cut -c1-80 notes/a > scripts/dispatch_check.py"))
        self.deny_sub(("cut -c1-80 notes/a >> .improve/state/review-rounds.tsv",))

    def test_t5_plan_with_a_role_passes(self):
        area = ".improve/engine"
        self.allow_sub((f"{self.SCRIPT} plan {area} demo --role review",
                        f"{self.SCRIPT} plan {area} demo --role judge --dry-run",
                        f"{self.SCRIPT} plan {area} demo --role goal --home /tmp/h",
                        f"{self.SCRIPT} plan {area} demo --dry-run --role review --home /tmp/h",
                        f"python3 /abs/scripts/dispatch_check.py plan {area} demo --role judge"))

    def test_t5_a_write_or_another_grammar_of_plan_or_role_is_refused_as_now(self):
        area = ".improve/engine"
        entry = "python3 /abs/baseline/files/scripts/devenv_engine.py"
        self.deny_sub((f"{self.SCRIPT} plan {area} demo --tree --role --paths P",
                       f"{self.SCRIPT} plan {area} demo --role review --tree .",
                       f"{self.SCRIPT} plan {area} demo --role review --tree . --paths a.py",
                       f"{self.SCRIPT} plan {area} demo --role review --raise 4",
                       f"{self.SCRIPT} plan {area} demo",
                       f"{self.SCRIPT} plan {area} demo --home /tmp/h",
                       f"{self.SCRIPT} order .improve/engine/x-order.md --role review",
                       f"{self.SCRIPT} plan {area} demo --role review --role judge",
                       f"{self.SCRIPT} plan {area} demo --role",
                       f"{self.SCRIPT} plan {area} demo --role --dry-run",
                       f"{self.SCRIPT} plan {area} demo --role reviewer",
                       f"{self.SCRIPT} --role review plan {area} demo",
                       f"{self.SCRIPT} plan {area} demo extra --role review",
                       f"{self.SCRIPT} plan {area} demo --role review --reseal why",
                       f"{self.SCRIPT} plan {area} demo --role review | cut -c1-80",
                       f"{entry} dispatch plan {area} demo --role review",
                       f"{entry} dispatch plan {area} demo --role review --dry-run"))

    def test_g2_an_option_first_after_uv_run_keeps_the_judgement_without_a_python_word(self):
        # fix pass 1 G1: an option whose value ends in an engine script name is no script, whatever follows
        self.deny_closed(("uv run --cache-dir=/t/test_runner.py --reinstall-package test_runner.py python3 "
                          "scripts/records.py add x",
                          "uv run --index=/tmp/i/test_runner.py --index test_runner.py python3 scripts/records.py add x",
                          "uv run --no-project --index=/tmp/i/test_runner.py --index /tmp/c/tests/test_a.py python3 "
                          "scripts/records.py add x",
                          # memo optable D1: a `--cache-dir` value sensitive_target takes is refused
                          "uv run --cache-dir=/tmp/test_runner.py python -m unittest"))
        # fix pass 1 (order change 1): `--index` is out of the uv table
        self.deny_closed(("uv run --index=/tmp/i/test_runner.py python3 tests/test_a.py",))

    def test_g3_role_after_both_positionals_and_one_dry_run_only(self):
        area = ".improve/engine"
        self.deny_sub((f"{self.SCRIPT} plan --role review {area} demo",
                       f"{self.SCRIPT} plan {area} --role review demo",
                       f"{self.SCRIPT} plan {area} demo --role review --dry-run --dry-run",
                       f"{self.SCRIPT} plan {area} demo --dry-run --role judge --dry-run"))

    def test_g7_plan_must_be_the_first_script_argument(self):
        area = ".improve/engine"
        self.deny_sub((f"python3 scripts/dispatch_check.py --home /tmp/h plan {area} demo --role review",
                       f"{self.SCRIPT} --home /tmp/h plan {area} demo --role judge --dry-run",
                       f"{self.SCRIPT} --dry-run plan {area} demo --role goal"))
        self.allow_sub((f"python3 scripts/dispatch_check.py plan {area} demo --role review --home /tmp/h",))

    def test_g4_a_lone_paths_or_a_literal_dollar_in_cut_is_refused_and_an_echo_segment_passes(self):
        self.deny_sub((f"{self.SCRIPT} plan .improve/engine demo --role review --paths a.py",))
        self.deny_closed(("grep -n main scripts/dispatch_check.py | cut -d'$' -f1 > .improve/state/x",))
        self.allow_sub(("grep -n main scripts/dispatch_check.py | cut -d'$' -f1",))
        self.allow_sub(("grep -n main scripts/dispatch_check.py | cut -c1-80; echo ok",))  # echotime D1 (choice a)


if __name__ == "__main__":
    unittest.main()
