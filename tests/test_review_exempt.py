"""Tests for scripts/review_exempt.py: the review round exemption record and its exact check.

Every run uses a temporary git project and a temporary HOME (user rules layer, session transcripts); nothing here
reads the real home folder. `--home` is refused together with a transcript check, so the tests set HOME.
"""
import contextlib
import importlib.util
import io
import json
import os
import types
from unittest import mock
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "review_exempt.py"
SESSION = "00000000-0000-4000-8000-0000000000e5"
QUOTE = "3. allow one more round"
LABEL4 = "Run round 4 once"  # the engine's accept label for round 4
LEDGER = Path(".improve") / "state" / "review-exemptions.tsv"
OK, NONE, USAGE, CONFIG, FILE_ERROR, NOT_FOUND, UNREADABLE = 0, 1, 2, 3, 5, 6, 7


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


class ExemptCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        self.ledger = self.repo / LEDGER

    def run_tool(self, *args, cwd=None):
        """In process, with HOME set to the temporary home and the account home given to main() the same: the CLI
        has no argument for it (a transcript check reads the account's own home only)."""
        spec = importlib.util.spec_from_file_location("review_exempt_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main([str(a) for a in args], account_home=self.home)
        return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

    def run_cli(self, *args, home=None):
        env = dict(os.environ, HOME=str(home or self.home), USERPROFILE=str(home or self.home))
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              encoding="utf-8", env=env, cwd=str(self.tmp), timeout=60)

    def record(self, key="k1-review", rnd="4", quote=QUOTE, session=SESSION, *extra, where=None):
        return self.run_tool("record", str(where or self.repo), "--key", key, "--round", rnd, "--quote", quote,
                             "--session", session, *extra)

    def check(self, key="k1-review", rnd="4", *extra, where=None):
        return self.run_tool("check", str(where or self.repo), "--key", key, "--round", rnd, *extra)

    def rows(self, ledger=None):
        text = (ledger or self.ledger).read_text(encoding="utf-8")
        return [ln for ln in text.split("\n") if ln and not ln.startswith("#")]

    def one_reason_line(self, proc):
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertTrue(proc.stderr.startswith("review_exempt: "), proc.stderr)

    def project_layer(self, text, top=None):
        folder = (top or self.repo) / ".claude"
        folder.mkdir(exist_ok=True)
        (folder / "devenv.local.md").write_text(text, encoding="utf-8")

    def transcript(self, *records):
        folder = self.home / ".claude" / "projects" / "-any-project"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{SESSION}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


class RecordTests(ExemptCase):
    def test_record_writes_one_row_in_the_fixed_place(self):
        proc = self.record()
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn(str(self.ledger), proc.stdout)
        rows = self.rows()
        self.assertEqual(1, len(rows))
        key, rnd, quote, session, utc, evidence = rows[0].split("\t")
        self.assertEqual(("k1-review", "4", QUOTE, SESSION, "-"), (key, rnd, json.loads(quote), session, evidence))
        self.assertRegex(utc, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue(self.ledger.read_text(encoding="utf-8").startswith("# "), "a header line names the columns")

    def test_a_link_in_the_ledger_path_is_refused_and_nothing_is_written_outside(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        for name, link, target in (("state", self.ledger.parent, outside),
                                   ("file", self.ledger, outside / "new.tsv")):
            with self.subTest(name=name):
                link.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(target, link)
                try:
                    proc = self.record()
                    self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout)
                    self.assertIn("link", proc.stderr)
                    self.assertEqual([], sorted(outside.iterdir()))
                    self.assertEqual(FILE_ERROR, self.check().returncode)
                finally:
                    os.unlink(link)

    def test_duplicate_key_and_round_is_refused(self):
        self.assertEqual(OK, self.record().returncode)
        proc = self.record(quote="another answer")
        self.assertEqual(NONE, proc.returncode)
        self.one_reason_line(proc)
        self.assertIn("already", proc.stderr)
        self.assertEqual(1, len(self.rows()))
        self.assertEqual(OK, self.record(rnd="5").returncode, "another round of the same key is a new row")
        self.assertEqual(OK, self.record(key="k2-review").returncode)
        self.assertEqual(3, len(self.rows()))

    def test_empty_quote_and_bad_values_are_usage_errors(self):
        for kwargs in ({"quote": ""}, {"quote": "  \n\t "}, {"rnd": "0"}, {"rnd": "-1"}, {"rnd": "4.0"},
                       {"rnd": "04"}, {"key": "bad key"}, {"key": "a\tb"}, {"session": "../x"}, {"session": "abc"}):
            with self.subTest(kwargs):
                proc = self.record(**kwargs)
                self.assertEqual(USAGE, proc.returncode, proc.stderr)
                self.assertFalse(self.ledger.exists())

    def test_quote_with_tabs_and_newlines_stays_one_row(self):
        quote = 'line one\n\tline two "quoted" \u2028 end'
        self.assertEqual(OK, self.record(quote=quote).returncode)
        rows = self.rows()
        self.assertEqual(1, len(rows))
        self.assertEqual(quote, json.loads(rows[0].split("\t")[2]))
        self.assertEqual(OK, self.check().returncode)

    def test_a_file_without_a_final_line_break_gets_one_before_the_row(self):
        self.ledger.parent.mkdir(parents=True)
        with self.ledger.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("# h\nk1-review\t4\t\"yes\"\t" + SESSION + "\t2026-11-10T00:00:00Z\t-")
        self.assertEqual(OK, self.record("k2-review", "5", "yes").returncode)
        self.assertEqual(OK, self.check().returncode, "the older row still parses")
        self.assertEqual(OK, self.check("k2-review", "5").returncode)
        self.assertEqual(2, len(self.rows()))

    def test_home_with_a_transcript_check_is_refused(self):
        for flag in ("--verify-transcript", "--require-key-in-question"):
            with self.subTest(flag):
                proc = self.record("k1-review", "4", QUOTE, SESSION, flag, "--home", str(self.tmp / "forge"))
                self.assertEqual(USAGE, proc.returncode)
                self.assertIn("--home", proc.stderr)
                self.assertEqual(USAGE, self.check("k1-review", "4", flag, "--home", str(self.tmp)).returncode)
        self.assertEqual(OK, self.record("k1-review", "4", QUOTE, SESSION, "--home", str(self.home)).returncode)

    def test_usage_errors(self):
        for args in (("record", str(self.repo), "--key", "k"), ("check", str(self.repo), "--round", "4"),
                     ("check", str(self.repo), "--key", "k", "--round", "x"), ("nope",), (),
                     ("check", str(self.tmp / "missing"), "--key", "k", "--round", "4"),
                     ("check", str(self.repo), "--key", "k", "--round", "4", "--bogus")):
            with self.subTest(args):
                self.assertEqual(USAGE, self.run_tool(*args).returncode)


class CheckTests(ExemptCase):
    def test_no_file_is_no_exemption(self):
        proc = self.check()
        self.assertEqual(NONE, proc.returncode)
        self.one_reason_line(proc)

    def test_exactly_one_matching_row_exempts_that_round_only(self):
        self.record()
        self.assertEqual(OK, self.check().returncode)
        self.assertEqual(NONE, self.check(rnd="5").returncode, "one row exempts one round")
        self.assertEqual(NONE, self.check(rnd="3").returncode)
        self.assertEqual(NONE, self.check(key="k2-review").returncode)
        self.assertEqual(NONE, self.check(key="k1-revie").returncode, "no prefix match")

    def test_two_matching_rows_are_a_file_error(self):
        self.record()
        line = self.rows()[-1]
        with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
        proc = self.check()
        self.assertEqual(FILE_ERROR, proc.returncode)
        self.one_reason_line(proc)
        self.assertIn("2 rows", proc.stderr)
        self.assertEqual(NONE, self.check(rnd="5").returncode, "other rounds are still judged")

    def test_broken_file_is_a_file_error(self):
        self.record()
        tail = "\t" + SESSION + "\t2026-01-01T00:00:00Z\t-\n"
        for bad in ("k1-review\tfour\n", "k9\t9\tnot json" + tail, "k9\t9\t\"\"" + tail, "k9\t09\t\"q\"" + tail,
                    "k9\t9\t\"q\"\t" + SESSION + "\t2026-01-01T00:00:00Z\n", "k9\t9\t\"q\"" + tail[:-2] + "a b\n"):
            with self.subTest(bad):
                original = self.ledger.read_text(encoding="utf-8")
                with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(bad)
                proc = self.check()
                self.assertEqual(FILE_ERROR, proc.returncode)
                self.one_reason_line(proc)
                self.assertIn("line 3", proc.stderr)
                self.assertEqual(FILE_ERROR, self.record(rnd="6").returncode, "record refuses a broken file")
                with self.ledger.open("w", encoding="utf-8", newline="\n") as fh:
                    fh.write(original)

    def test_improve_root_from_a_layer_moves_the_file(self):
        self.project_layer("## paths\nimprove_root: .work\n")
        self.assertEqual(OK, self.record().returncode)
        self.assertTrue((self.repo / ".work" / "state" / "review-exemptions.tsv").is_file())
        self.assertFalse(self.ledger.exists())
        self.assertEqual(OK, self.check().returncode)

    def test_paths_that_do_not_resolve_are_a_configuration_error(self):
        for text in ("## paths\nimprove_root: /abs\n", "## paths\nimprove_root: ../up\n",
                     "## paths\nimprove_root: a\nimprove_root: b\n", "## paths\nartifacts_root: .improve/x\n"):
            with self.subTest(text):
                self.project_layer(text)
                for proc in (self.record(), self.check()):
                    self.assertEqual(CONFIG, proc.returncode, proc.stderr)
                    self.one_reason_line(proc)
                    self.assertIn("paths", proc.stderr)
                self.assertFalse(self.ledger.exists())

    def test_outside_git_is_a_configuration_error(self):
        folder = self.tmp / "plain"
        folder.mkdir()
        self.assertEqual(CONFIG, self.record(where=folder).returncode)
        self.assertEqual(CONFIG, self.check(where=folder).returncode)

    def test_a_linked_worktree_uses_the_main_worktree_file(self):
        (self.repo / "f").write_text("x", encoding="utf-8")
        git(self.repo, "add", "f")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c")
        tree = self.tmp / "tree"
        git(self.repo, "worktree", "add", "-q", "-b", "lane", str(tree))
        self.project_layer("## paths\nimprove_root: .lane-own\n", top=tree)
        self.assertEqual(OK, self.record(where=tree / ".claude").returncode)
        self.assertTrue(self.ledger.is_file(), "written in the main worktree")
        self.assertFalse((tree / ".lane-own").exists())
        self.assertEqual(OK, self.check().returncode)
        self.assertEqual(OK, self.check(where=tree).returncode)


class TranscriptTests(ExemptCase):
    def human(self, text):
        return {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}

    def test_the_accept_label_as_a_whole_user_message_or_a_dialog_answer_is_found(self):
        self.transcript(dict(self.human(f"  {LABEL4}\n"), uuid="u-typed"))
        self.assertEqual(OK, self.record("k1-review", "4", LABEL4, SESSION, "--verify-transcript").returncode)
        self.assertEqual("u-typed", self.rows()[0].split("\t")[5], "the matched record is the row's evidence")
        self.assertEqual(OK, self.check("k1-review", "4", "--verify-transcript").returncode)
        def answer(text):
            return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]},
                    "toolUseResult": {"answers": {"Run one more round?": text}}}
        self.transcript(self.human("hello"), answer(LABEL4 + ", then stop"))
        self.assertEqual(NOT_FOUND, self.record("k2-review", "4", LABEL4, SESSION, "--verify-transcript").returncode,
                         "an answer holding the label is not the label")
        self.transcript(self.human("hello"), answer(LABEL4))
        self.assertEqual(OK, self.record("k2-review", "4", LABEL4, SESSION, "--verify-transcript").returncode)

    def test_with_a_transcript_check_the_quote_is_the_accept_label(self):
        self.transcript(self.human(QUOTE), self.human("Run round 5 once"))
        for quote in (QUOTE, "Run round 5 once", "run round 4 once", "Run round 4 once."):
            with self.subTest(quote):
                proc = self.record("k1-review", "4", quote, SESSION, "--verify-transcript")
                self.assertEqual(USAGE, proc.returncode)
                self.assertIn("Run round 4 once", proc.stderr)
        self.assertEqual(OK, self.record("k1-review", "4", QUOTE, SESSION).returncode, "without a check, any quote")
        proc = self.check("k1-review", "4", "--verify-transcript")
        self.assertEqual(NOT_FOUND, proc.returncode, "a row whose quote is not the label is never backed")
        self.assertIn("accept label", proc.stderr)

    def test_quote_not_in_the_transcript_is_refused(self):
        self.transcript(self.human("something else"), self.human(f"ok, {LABEL4}."),
                        {"type": "assistant", "message": {"role": "assistant", "content": LABEL4}},
                        {"type": "user", "isMeta": True, "origin": {"kind": "human"},
                         "message": {"role": "user", "content": LABEL4}})
        proc = self.record("k1-review", "4", LABEL4, SESSION, "--verify-transcript")
        self.assertEqual(NOT_FOUND, proc.returncode)
        self.one_reason_line(proc)
        self.assertIn("not found", proc.stderr)
        self.assertFalse(self.ledger.exists())
        self.assertEqual(OK, self.record("k1-review", "4", LABEL4).returncode)
        self.assertEqual(OK, self.check().returncode, "the check reads the transcript only when asked")
        self.assertEqual(NOT_FOUND, self.check("k1-review", "4", "--verify-transcript").returncode)

    def test_unreadable_transcript_is_could_not_check(self):
        proc = self.record("k1-review", "4", LABEL4, SESSION, "--verify-transcript")
        self.assertEqual(UNREADABLE, proc.returncode)
        self.one_reason_line(proc)
        self.assertIn("could not check", proc.stderr)
        self.assertFalse(self.ledger.exists())
        self.record("k1-review", "4", LABEL4)
        self.assertEqual(UNREADABLE, self.check("k1-review", "4", "--verify-transcript").returncode)
        self.transcript({"type": "summary", "summary": QUOTE})
        proc = self.check("k1-review", "4", "--verify-transcript")
        self.assertEqual(UNREADABLE, proc.returncode, "a transcript with no user record cannot be judged")
        self.assertIn("could not check", proc.stderr)


class KeyInQuestionTests(ExemptCase):
    """--require-key-in-question: the answer must be a whole dialog answer to a question that names the key and the
    round. The record shape is the one a real transcript holds for a question dialog answer (toolUseResult.questions
    and .answers, the question text as the answers key, no origin field)."""

    YES = LABEL4

    def dialog(self, question, answer, uuid="u-1"):
        return {"type": "user", "uuid": uuid, "sourceToolAssistantUUID": "a1",
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                                         "content": f'The user answered: "{question}"="{answer}".'}]},
                "toolUseResult": {"questions": [{"question": question, "header": "Rounds", "multiSelect": False,
                                                 "options": [{"label": answer, "description": ""}]}],
                                  "answers": {question: answer}, "annotations": {}}}

    def human(self, text):
        return {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}

    def question(self, key="T-12", rnd="4"):
        return f"Review target {key} has used its 3 review rounds and still has blocking findings. Run round {rnd} once more?"

    def strict(self, key, rnd, quote):
        return self.record(key, rnd, quote, SESSION, "--require-key-in-question")

    def test_answer_to_the_question_for_that_key_and_round(self):
        self.transcript(self.human("hi"), self.dialog(self.question(), self.YES, "u-k12"))
        proc = self.strict("T-12", "4", self.YES)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual("u-k12", self.rows()[0].split("\t")[5])
        self.assertEqual(OK, self.check("T-12", "4", "--require-key-in-question").returncode)

    def test_another_target_is_refused_and_a_key_inside_a_longer_key_does_not_count(self):
        self.transcript(self.dialog(self.question("T-12"), self.YES))
        self.assertEqual(NOT_FOUND, self.strict("T-1", "4", self.YES).returncode)
        self.assertEqual(NOT_FOUND, self.strict("T-13", "4", self.YES).returncode)
        self.transcript(self.dialog(self.question("pre-T-12"), self.YES))
        self.assertEqual(NOT_FOUND, self.strict("T-12", "4", self.YES).returncode)
        self.transcript(self.dialog("Review target T-12. Run round 4 once more?", self.YES))
        self.assertEqual(OK, self.strict("T-12", "4", self.YES).returncode, "punctuation after the key is a boundary")

    def test_another_round_is_refused(self):
        self.transcript(self.dialog(self.question(rnd="4"), self.YES))
        for rnd in ("5", "9", "3", "40"):
            with self.subTest(rnd):
                self.assertEqual(NOT_FOUND, self.strict("T-12", rnd, f"Run round {rnd} once").returncode)
        self.assertFalse(self.ledger.exists())

    def test_the_accept_label_of_another_round_is_refused(self):
        self.transcript(self.dialog(self.question(rnd="4"), "Run round 5 once"))
        self.assertEqual(NOT_FOUND, self.strict("T-12", "4", LABEL4).returncode)
        self.assertEqual(NOT_FOUND, self.strict("T-12", "5", "Run round 5 once").returncode,
                         "the question asks about round 4")
        self.transcript(self.dialog(self.question(rnd="4"), LABEL4))
        self.assertEqual(OK, self.strict("T-12", "4", LABEL4).returncode)

    def test_a_decline_or_part_of_an_answer_is_refused(self):
        decline = "Stop here and list the open findings"
        self.transcript(self.dialog(self.question(), decline))
        self.assertEqual(NOT_FOUND, self.strict("T-12", "4", self.YES).returncode)
        proc = self.strict("T-12", "4", decline)
        self.assertEqual(USAGE, proc.returncode, "a whole decline is not the accept label")
        self.assertFalse(self.ledger.exists())
        self.transcript(self.dialog(self.question(), self.YES))
        self.assertEqual(USAGE, self.strict("T-12", "4", "Run round 4").returncode, "part of the label")

    def test_one_dialog_answer_backs_one_row(self):
        self.transcript(self.dialog(self.question(), self.YES, "u-same"),
                        self.dialog("Review target T-12, round 4, and T-99 round 4: Run round 4 once more?",
                                    self.YES, "u-other"))
        self.assertEqual(OK, self.strict("T-12", "4", self.YES).returncode)
        proc = self.strict("T-99", "4", self.YES)
        self.assertEqual(OK, proc.returncode, "the second answer names T-99 too")
        self.assertEqual(["u-same", "u-other"], [r.split("\t")[5] for r in self.rows()])
        self.transcript(self.dialog("Targets T-12 and T-77: Run round 4 once more?", self.YES, "u-shared"))
        self.assertEqual(OK, self.strict("T-77", "4", self.YES).returncode)
        proc = self.strict("T-12", "4", self.YES)
        self.assertEqual(NONE, proc.returncode, "the T-12 round 4 row exists already")
        with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"T-55\t4\t\"{self.YES}\"\t{SESSION}\t2026-11-10T00:00:00Z\tu-shared\n")
        self.assertEqual(NOT_FOUND, self.check("T-77", "4", "--require-key-in-question").returncode,
                         "an answer that backs two rows backs neither")

    def test_the_same_answer_cannot_back_a_second_row(self):
        self.transcript(self.dialog("Targets T-12 and T-77: Run round 4 once more?", self.YES, "u-both"))
        self.assertEqual(OK, self.strict("T-12", "4", self.YES).returncode)
        proc = self.strict("T-77", "4", self.YES)
        self.assertEqual(NOT_FOUND, proc.returncode)
        self.assertIn("already backs another row", proc.stderr)
        self.assertEqual(1, len(self.rows()))

    def test_check_matches_the_row_evidence(self):
        self.transcript(self.dialog(self.question(), self.YES, "u-a"))
        self.assertEqual(OK, self.strict("T-12", "4", self.YES).returncode)
        self.transcript(self.dialog(self.question(), self.YES, "u-b"))
        self.assertEqual(NOT_FOUND, self.check("T-12", "4", "--require-key-in-question").returncode,
                         "the answer the row names is gone")

    def test_a_typed_answer_is_not_enough(self):
        self.transcript(self.human(self.YES), self.dialog("Run one more round?", self.YES))
        proc = self.strict("T-12", "4", self.YES)
        self.assertEqual(NOT_FOUND, proc.returncode)
        self.assertIn("names T-12", proc.stderr)
        self.assertEqual(OK, self.record("T-12", "4", self.YES, SESSION, "--verify-transcript").returncode,
                         "without the flag a whole typed answer counts")

    def test_a_second_copy_of_the_transcript_closes_the_check(self):
        self.transcript(self.dialog(self.question(), self.YES, "u-real"))
        self.assertEqual(OK, self.strict("T-12", "4", self.YES).returncode)
        forged = self.home / ".claude" / "projects" / "zz-forged" / f"{SESSION}.jsonl"
        forged.parent.mkdir(parents=True)
        forged.write_text(json.dumps(self.dialog(self.question("T-88"), self.YES, "u-forged")) + "\n", encoding="utf-8")
        os.utime(forged, (4102444800, 4102444800))  # a future time: the newest copy
        proc = self.strict("T-88", "4", self.YES)
        self.assertEqual(UNREADABLE, proc.returncode)
        self.assertIn("2 transcripts", proc.stderr)
        self.assertEqual(UNREADABLE, self.check("T-12", "4", "--require-key-in-question").returncode)
        self.assertEqual(1, len(self.rows()))

    def test_a_home_other_than_the_account_home_closes_the_check(self):
        self.transcript(self.dialog(self.question(), self.YES))
        proc = self.run_cli("record", str(self.repo), "--key", "T-12", "--round", "4", "--quote", self.YES,
                            "--session", SESSION, "--require-key-in-question")
        self.assertEqual(UNREADABLE, proc.returncode, proc.stderr)
        self.assertIn("account", proc.stderr)
        self.assertFalse(self.ledger.exists())
        proc = self.run_cli("record", str(self.repo), "--key", "T-12", "--round", "4", "--quote", QUOTE,
                            "--session", SESSION)
        self.assertEqual(OK, proc.returncode, "without a transcript check HOME only picks the user layer")

    def test_rows_written_without_a_check_are_never_backed(self):
        self.transcript(self.dialog("Targets T-1 and T-2: Run round 4 once more?", self.YES, "u-one"))
        for key in ("T-1", "T-2"):
            self.assertEqual(OK, self.record(key, "4", self.YES, SESSION).returncode)
            proc = self.check(key, "4", "--require-key-in-question")
            self.assertEqual(NOT_FOUND, proc.returncode)
            self.assertIn("without a transcript check", proc.stderr)

    def test_key_characters_next_to_the_key_make_another_key(self):
        for question, key, code in (("Review target T-1.2: Run round 4 once more?", "T-1", NOT_FOUND),
                                    ("Review target T-1/x: Run round 4 once more?", "T-1", NOT_FOUND),
                                    ("Review target pre.T-1: Run round 4 once more?", "T-1", NOT_FOUND),
                                    ("Review target T-1@b: Run round 4 once more?", "T-1", NOT_FOUND),
                                    ("Review target T-1.2: Run round 4 once more?", "T-1.2", OK),
                                    ("Is T-1. Run round 4 once more?", "T-1", OK),
                                    ("Target (T-1), run round 4 once more?", "T-1", OK)):
            with self.subTest(question=question, key=key):
                self.ledger.unlink(missing_ok=True)
                self.transcript(self.dialog(question, self.YES))
                self.assertEqual(code, self.strict(key, "4", self.YES).returncode)

    def test_the_flag_reads_the_transcript_by_itself(self):
        proc = self.strict("T-12", "4", LABEL4)
        self.assertEqual(UNREADABLE, proc.returncode)


SESSION2 = "00000000-0000-4000-8000-0000000000e6"


class EvidenceIdentityTests(ExemptCase):
    """One answer backs one row: an answer is a (session, evidence) pair, the pick happens under the lock, and the
    ledger's last line break is read as bytes (cases from a cross review)."""

    def dialog(self, question, answer, uuid=None):
        rec = {"type": "user", "sourceToolAssistantUUID": "a1",
               "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                                        "content": "answered"}]},
               "toolUseResult": {"questions": [{"question": question, "header": "Rounds", "multiSelect": False,
                                                "options": [{"label": answer, "description": ""}]}],
                                 "answers": {question: answer}, "annotations": {}}}
        if uuid:
            rec["uuid"] = uuid
        return rec

    def write_transcript(self, session, *records):
        folder = self.home / ".claude" / "projects" / f"-p-{session[-2:]}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{session}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")

    def question(self, key):
        return f"Review target {key} has used its 3 review rounds. Run round 4 once more?"

    def test_line_evidence_of_two_sessions_is_two_answers(self):
        self.write_transcript(SESSION, self.dialog(self.question("T-1"), LABEL4))
        self.write_transcript(SESSION2, self.dialog(self.question("T-2"), LABEL4))
        self.assertEqual(OK, self.record("T-1", "4", LABEL4, SESSION, "--require-key-in-question").returncode)
        proc = self.record("T-2", "4", LABEL4, SESSION2, "--require-key-in-question")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(["line1", "line1"], [r.split("\t")[5] for r in self.rows()])
        for key in ("T-1", "T-2"):
            self.assertEqual(OK, self.check(key, "4", "--require-key-in-question").returncode)

    def test_the_answer_is_picked_under_the_lock(self):
        """A record that read the ledger before another one wrote picks a still unused answer instead of failing."""
        spec = importlib.util.spec_from_file_location("review_exempt_race", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        real = module.read_rows
        calls = []

        def stale_first(path):
            calls.append(path)
            return [] if len(calls) == 1 else real(path)

        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_text(module.HEADER + "\t".join(("T-1", "4", json.dumps(LABEL4), SESSION,
                                                           "2026-11-11T00:00:00Z", "u1")) + "\n", encoding="utf-8")
        module.read_rows = stale_first
        module.transcript_matches = lambda *a, **k: ["u1", "u2"]
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = module.main(["record", str(self.repo), "--key", "T-2", "--round", "4", "--quote", LABEL4,
                                "--session", SESSION, "--require-key-in-question"], account_home=self.home)
        self.assertEqual(OK, code, err.getvalue())
        self.assertEqual("u2", self.rows()[-1].split("\t")[5])

    def test_a_last_line_without_a_line_break_ending_in_a_wide_character(self):
        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_bytes("# \ud55c".encode("utf-8"))
        proc = self.record()
        self.assertEqual(OK, proc.returncode, proc.stderr)
        text = self.ledger.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# \ud55c\nk1-review\t4\t"), text)


if __name__ == "__main__":
    unittest.main()
