"""Tests for scripts/review_exempt.py: the review round exemption record and its exact check.

Every run uses a temporary git project and a temporary home (user rules layer, session transcripts) passed with
--home; nothing here reads the real home folder.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "review_exempt.py"
SESSION = "00000000-0000-4000-8000-0000000000e5"
QUOTE = "3. allow one more round"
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
        env = dict(os.environ, HOME=str(self.tmp / "not-home"), USERPROFILE=str(self.tmp / "not-home"))
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              encoding="utf-8", env=env, cwd=str(cwd or self.tmp), timeout=60)

    def record(self, key="k1-review", rnd="4", quote=QUOTE, session=SESSION, *extra, where=None):
        return self.run_tool("record", str(where or self.repo), "--key", key, "--round", rnd, "--quote", quote,
                             "--session", session, "--home", str(self.home), *extra)

    def check(self, key="k1-review", rnd="4", *extra, where=None):
        return self.run_tool("check", str(where or self.repo), "--key", key, "--round", rnd,
                             "--home", str(self.home), *extra)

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
        key, rnd, quote, session, utc = rows[0].split("\t")
        self.assertEqual(("k1-review", "4", QUOTE, SESSION), (key, rnd, json.loads(quote), session))
        self.assertRegex(utc, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue(self.ledger.read_text(encoding="utf-8").startswith("# "), "a header line names the columns")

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
        for bad in ("k1-review\tfour\n", "k9\t9\tnot json\t" + SESSION + "\t2026-01-01T00:00:00Z\n",
                    "k9\t9\t\"\"\t" + SESSION + "\t2026-01-01T00:00:00Z\n",
                    "k9\t09\t\"q\"\t" + SESSION + "\t2026-01-01T00:00:00Z\n"):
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

    def test_quote_from_a_user_message_or_a_dialog_answer_is_found(self):
        self.transcript(self.human(f"ok,   {QUOTE}."))
        self.assertEqual(OK, self.record("k1-review", "4", QUOTE, SESSION, "--verify-transcript").returncode)
        self.assertEqual(OK, self.check("k1-review", "4", "--verify-transcript").returncode)
        answer = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]},
                  "toolUseResult": {"answers": {"Run one more round?": "Yes, once"}}}
        self.transcript(self.human("hello"), answer)
        self.assertEqual(OK, self.record("k2-review", "4", "Yes, once", SESSION, "--verify-transcript").returncode)

    def test_quote_not_in_the_transcript_is_refused(self):
        self.transcript(self.human("something else"),
                        {"type": "assistant", "message": {"role": "assistant", "content": QUOTE}},
                        {"type": "user", "isMeta": True, "origin": {"kind": "human"},
                         "message": {"role": "user", "content": QUOTE}})
        proc = self.record("k1-review", "4", QUOTE, SESSION, "--verify-transcript")
        self.assertEqual(NOT_FOUND, proc.returncode)
        self.one_reason_line(proc)
        self.assertIn("not found", proc.stderr)
        self.assertFalse(self.ledger.exists())
        self.assertEqual(OK, self.record().returncode)
        self.assertEqual(OK, self.check().returncode, "the check reads the transcript only when asked")
        self.assertEqual(NOT_FOUND, self.check("k1-review", "4", "--verify-transcript").returncode)

    def test_unreadable_transcript_is_could_not_check(self):
        proc = self.record("k1-review", "4", QUOTE, SESSION, "--verify-transcript")
        self.assertEqual(UNREADABLE, proc.returncode)
        self.one_reason_line(proc)
        self.assertIn("could not check", proc.stderr)
        self.assertFalse(self.ledger.exists())
        self.record()
        self.assertEqual(UNREADABLE, self.check("k1-review", "4", "--verify-transcript").returncode)
        self.transcript({"type": "summary", "summary": QUOTE})
        proc = self.check("k1-review", "4", "--verify-transcript")
        self.assertEqual(UNREADABLE, proc.returncode, "a transcript with no user record cannot be judged")
        self.assertIn("could not check", proc.stderr)


class KeyInQuestionTests(ExemptCase):
    """--require-key-in-question: the answer must be a dialog answer whose question names the key. The record shape
    is the one a real transcript holds for a question dialog answer (toolUseResult.questions and .answers, the
    question text as the answers key, no origin field)."""

    def dialog(self, question, answer):
        return {"type": "user", "sourceToolAssistantUUID": "a1",
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                                         "content": f'The user answered: "{question}"="{answer}".'}]},
                "toolUseResult": {"questions": [{"question": question, "header": "Rounds", "multiSelect": False,
                                                 "options": [{"label": answer, "description": ""}]}],
                                  "answers": {question: answer}, "annotations": {}}}

    def human(self, text):
        return {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}

    def test_answer_to_a_question_that_names_the_key(self):
        self.transcript(self.human("hi"), self.dialog("Review target k1-review has used its 3 rounds. Run round 4?",
                                                      "Yes, run round 4 once"))
        proc = self.record("k1-review", "4", "Yes, run round 4 once", SESSION, "--require-key-in-question")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(OK, self.check("k1-review", "4", "--require-key-in-question").returncode)

    def test_question_without_the_key_or_a_typed_answer_is_not_enough(self):
        self.transcript(self.human("Yes, run round 4 once"),
                        self.dialog("Run one more round?", "Yes, run round 4 once"))
        proc = self.record("k1-review", "4", "Yes, run round 4 once", SESSION, "--require-key-in-question")
        self.assertEqual(NOT_FOUND, proc.returncode)
        self.assertIn("names k1-review", proc.stderr)
        self.assertFalse(self.ledger.exists())
        self.assertEqual(OK, self.record("k1-review", "4", "Yes, run round 4 once", SESSION,
                                         "--verify-transcript").returncode, "without the flag a typed answer counts")
        self.assertEqual(NOT_FOUND, self.check("k1-review", "4", "--require-key-in-question").returncode)

    def test_the_flag_reads_the_transcript_by_itself(self):
        proc = self.record("k1-review", "4", QUOTE, SESSION, "--require-key-in-question")
        self.assertEqual(UNREADABLE, proc.returncode)


if __name__ == "__main__":
    unittest.main()
