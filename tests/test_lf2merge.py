"""The order of the two line-end marks in the three review definitions."""
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parent.parent / "baseline" / "files" / "agents"
# Agent names are split as test_docs requires.
REVIEW_DEFS = ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max")
ORDER_SENTENCE = (
    "A fix sentence you end with `(adds a condition)` keeps that mark at its own end; when that sentence is the "
    "last one on a finding line, the method mark follows it and stays last on the line."
)
METHOD_LINE = ("- End each result line (what changed, what was checked, what was found or what was judged; "
               "each finding line is one)")
ROUNDS_LINE = ("In every round, when a fix sentence you write creates a condition the order did not have, end that "
               "sentence with `(adds a condition)`.")
# Line 39 of each definition without the order sentence and the space before it.
LINE_BASE = (METHOD_LINE + " with how you know it, in parentheses: `(ran)` you ran it this time, `(reran)` you ran "
             "it again after a fix, `(read)` you read a file or an output without running anything, `(inferred)` "
             "you concluded it without observing it, `(unverified)` you could not check it. While lean mode is on, "
             "a return with none of these marks is sent back once; a return that holds only line 1, line 2")
REVIEWER_END = " and the verdict file path needs none."
LINE_END = {
    REVIEW_DEFS[0]: REVIEWER_END,
    REVIEW_DEFS[1]: REVIEWER_END,
    REVIEW_DEFS[2]: ", the verdict line and the verdict file path needs none.",
}


def lines_of(name):
    return (AGENTS / f"{name}.md").read_text(encoding="utf-8").split("\n")


class MarkOrderTests(unittest.TestCase):
    def test_the_order_sentence_sits_in_the_method_mark_line_between_the_mark_list_and_the_lean_sentence(self):
        for name in REVIEW_DEFS:
            with self.subTest(name=name):
                found = [line for line in lines_of(name) if ORDER_SENTENCE in line]
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0].count(ORDER_SENTENCE), 1)
                self.assertTrue(found[0].startswith(METHOD_LINE))
                self.assertIn("`(unverified)` you could not check it. " + ORDER_SENTENCE + " While lean mode is on,",
                              found[0])
                self.assertEqual(found[0].replace(" " + ORDER_SENTENCE, "", 1), LINE_BASE + LINE_END[name])

    def test_the_two_source_lines_are_still_there_once_each(self):
        for name in REVIEW_DEFS:
            with self.subTest(name=name):
                lines = lines_of(name)
                self.assertEqual(sum(1 for line in lines if line == ROUNDS_LINE), 1)
                self.assertEqual(sum(1 for line in lines if line.startswith(METHOD_LINE)), 1)


if __name__ == "__main__":
    unittest.main()
