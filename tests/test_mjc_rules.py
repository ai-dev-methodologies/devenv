"""Main judgment criteria (U1): the sentences in two rules files and three review agent definitions.

The tests read the shipped bundle files and assert the approved phrases, the section shapes and the cap-close
rule. A cap-close checker (`cap_close_problems`) judges the rule text; four mutations of the text must each
produce a problem. Nothing here writes a file.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "baseline" / "files"
SCOPE = FILES / "rules" / "main-session-scope.md"
ROUTING = FILES / "rules" / "subagent-model-routing.md"
# Agent names are split as test_docs requires.
EXPLORER_LOW = "explorer" + "-low"
EXECUTOR_MED = "executor" + "-med"
EXECUTOR_HIGH = "executor" + "-high"
EXECUTOR_MAX = "executor" + "-max"
REVIEWER_HIGH = "reviewer" + "-high"
REVIEWER_XHIGH = "reviewer" + "-xhigh"
JUDGE_MAX = "judge" + "-max"
FAMILY = "fa" + "ble"
MIDDLE_DOT = chr(0xB7)
REVIEW_DEFS = [FILES / "agents" / f"{name}.md" for name in (REVIEWER_HIGH, REVIEWER_XHIGH, JUDGE_MAX)]
EXECUTOR_DEFS = [FILES / "agents" / f"{name}.md" for name in (EXPLORER_LOW, EXECUTOR_MED, EXECUTOR_HIGH, EXECUTOR_MAX)]

CAP_OPEN = "When H is left at the round cap of a goal review and every H left is"
CAP_ONLY = "Only a goal review is closed at the cap this way"
NOT_CLOSED = "A review after implementation that still has H after its confirm round is not closed"
TAGS = ["`[H new]`", "`[H not closed]`", "`[H same cause]`"]


def read(path):
    return path.read_text(encoding="utf-8")


def section(text, heading):
    """Lines after the one line equal to `heading`, up to the next `## ` line."""
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if line == heading]
    if len(starts) != 1:
        raise AssertionError(f"{heading!r} appears {len(starts)} times, expected 1")
    out = []
    for line in lines[starts[0] + 1:]:
        if line.startswith("## "):
            break
        out.append(line)
    return out


def cap_close_problems(text):
    """Problems in the cap-close rule: only a goal review is closed by the handling table, and a review
    after implementation that still has H after its confirm round is not closed."""
    problems = []
    lines = text.split("\n")
    table = [line for line in lines if "handling table" in line]
    if len(table) != 1:
        problems.append(f"handling table is on {len(table)} lines, expected 1")
    for line in table:
        if CAP_OPEN not in line:
            problems.append("the handling-table line does not open with the goal review cap rule")
        if CAP_ONLY not in line:
            problems.append("the handling-table line does not say only a goal review is closed this way")
        if "after implementation" in line:
            problems.append("the handling-table line mentions a review after implementation")
    not_closed = [line for line in lines if NOT_CLOSED in line]
    if len(not_closed) != 1:
        problems.append(f"the not-closed rule is on {len(not_closed)} lines, expected 1")
    return problems


class RuleTestCase(unittest.TestCase):
    def assert_line(self, lines, *phrases):
        """One line of `lines` holds every phrase."""
        if not any(all(p in line for p in phrases) for line in lines):
            self.fail(f"no single line holds all of {phrases!r}")


class RoutingRule(RuleTestCase):
    def setUp(self):
        self.text = read(ROUTING)
        self.lines = self.text.split("\n")

    def test_plan_lane_line_in_routing_list(self):
        self.assert_line(self.lines, "Plan lane of a grade ③ change →", "of a grade ④ change →",
                         "The review before implementation and the goal review →",
                         f"`{EXECUTOR_HIGH}`", f"`{EXECUTOR_MAX}`", f"`{REVIEWER_HIGH}`")
        review = next(i for i, line in enumerate(self.lines) if line.startswith(f"   - Review → `{REVIEWER_HIGH}`"))
        self.assertIn("Plan lane of a grade ③ change →", self.lines[review + 1])

    def test_the_second_judgment_goes_to_the_project_lane_and_the_final_judge_keeps_the_final_verdicts(self):
        self.assert_line(self.lines, f"`judge-xhigh` (opus{MIDDLE_DOT}xhigh)", "permission and security controls included",
                         "`## second-judgment`", f"`judge-med` ({FAMILY}{MIDDLE_DOT}medium)",
                         f"`judge-unit-max` ({FAMILY}{MIDDLE_DOT}xhigh)", "devenv_engine.py second-judgment <toplevel>",
                         "does not fall back to the default lane", f"`{JUDGE_MAX}` ({FAMILY}{MIDDLE_DOT}xhigh)",
                         "used only for a final verdict", "On exit 0 it copies any stderr line of the command into its report",
                         "means the placed entry script is older than the engine")  # judgedef-u1:
        self.assertFalse(any("always goes to" in line for line in self.lines))  # judgedef-u1:
        self.assertFalse(any("The second adversarial lane" in line for line in self.lines))
        self.assert_line(self.lines, f"When {FAMILY} is not available", "does not run as another type",  # judgedef-u2:
                         "the Agent gate refuses any type but the lane", f"`judge-xhigh` (opus{MIDDLE_DOT}xhigh)",  # judgedef-u2:
                         "<toplevel>/.claude/devenv.local.md", "or removes that section to use the engine default",  # judgedef-u2:
                         "the session never edits that section itself", "Do not edit the agent definitions")  # judgedef-u2:
        self.assertFalse(any("runs as `judge-xhigh`" in line for line in self.lines))  # judgedef-u2:
        self.assertFalse(any(REVIEWER_XHIGH in line and "second judgment" in line for line in self.lines))  # judgedef-u1:
        self.assertFalse(any(f"change the {JUDGE_MAX} definition" in line for line in self.lines))

    def test_decision_points_section_position(self):
        self.assertEqual(sum(1 for line in self.lines if line == "## Decision points"), 1)
        headings = [line for line in self.lines if line.startswith("## ")]
        self.assertEqual(headings, ["## Principles", "## Decision points", "## Using the order check", "## Enforcement"])

    def test_decision_points_sentences(self):
        body = section(self.text, "## Decision points")
        self.assert_line(body, "At a decision point, and only there, the main session writes five lines in",
                         "`main-<order>.md`",
                         "goal, criterion, deciding fact and how it was checked, judgment, what would overturn it")
        self.assert_line(body, "A verdict with H 0 that sends the work to the next step needs no such lines")
        self.assert_line(body, "A project adds decision points in its own rules; taking one away is the user's decision")

    def test_decision_points_list_has_eight_numbered_lines(self):
        body = section(self.text, "## Decision points")
        numbered = [line for line in body if re.match(r"[1-8]\. ", line)]
        self.assertEqual([line[0] for line in numbered], list("12345678"))
        self.assertEqual(len([line for line in body if re.match(r"\d+\. ", line)]), 8)

    def test_decision_points_names_no_engine_script(self):
        body = "\n".join(section(self.text, "## Decision points"))
        for banned in ("dispatch-check", "Order file:", "devenv_engine"):
            self.assertNotIn(banned, body)


class ScopeRule(RuleTestCase):
    def setUp(self):
        self.text = read(SCOPE)
        self.lines = self.text.split("\n")

    def test_sections_present_once_and_last(self):
        for heading in ("## Reviews and rounds", "## What the user decides", "## Running lanes, costly checks, records"):
            self.assertEqual(sum(1 for line in self.lines if line == heading), 1, heading)
        self.assertEqual(sum(1 for line in self.lines if line == "## Decision points"), 0)
        headings = [line for line in self.lines if line.startswith("## ")]
        self.assertEqual(headings, ["## Reviews and rounds", "## What the user decides",
                                    "## Running lanes, costly checks, records"])

    def test_sections_are_a_head_line_and_bullets(self):
        counts = {"## Reviews and rounds": 6, "## What the user decides": 6, "## Running lanes, costly checks, records": 6}  # placed-u1: one more rule line
        for heading, count in counts.items():
            body = [line for line in section(self.text, heading) if line.strip()]
            self.assertTrue(all(line.startswith("- ") for line in body), heading)
            self.assertEqual(len(body), count, heading)

    def test_phrase_and_acceptance_counts_in_file(self):
        self.assertEqual(self.text.count("handling table"), 1)
        self.assertEqual(self.text.count("user's acceptance"), 1)

    def test_reviews_and_rounds_items(self):
        body = section(self.text, "## Reviews and rounds")
        self.assert_line(body, "The second judgment after implementation follows the grade, not the decision points")
        self.assert_line(body, "The goal review reads the whole order, design included, whether or not a review before implementation was run",
                         "Every goal review order asks whether the closing conditions, the write list, the prior line and the return format contradict each other",
                         "whether its H findings are in the revision", "which decisions were added after that review")
        self.assert_line(body, "A revision after a review holds the verdict's fix sentences and the user's decisions",
                         "`added after review: <place>`")
        self.assert_line(body, "A goal review and a review after implementation each get one confirm round after a round that leaves H",
                         "The review before implementation has no confirm round",
                         "whether each finding is closed and what the fix or revision added or changed", *TAGS)
        self.assert_line(body, CAP_OPEN, "the main session closes it with a handling table in", "`main-<order>.md`",
                         "the goal review opens the next step only with the user's acceptance", CAP_ONLY,
                         "Until the order check reads the tags, the main session keeps this rule itself", "`[H new]`")
        self.assert_line(body, NOT_CLOSED)

    def test_reviews_and_rounds_say_h_needs_an_evidence_field(self):  # evidence order, decision 5
        body = section(self.text, "## Reviews and rounds")
        self.assert_line(body, "A revision after a review holds the verdict's fix sentences",
                         "An H finding is one that carries an evidence field (`regress:`, `class:` with `origin:`, or "
                         "`quote:`) in its one `{H, …}` line, which its closing `}` ends",
                         "the return gate can send a verdict file",
                         "back once (not after another send-back of the same chain of stops, nor in auto mode)",
                         "`review record` writes line 2 as it is, so an H left without a field, in any shape, counts "
                         "as H and holds the close")
        self.assertNotIn("counts such a line as M", body)  # fix pass 7, V4
        self.assert_line(body, "A goal review and a review after implementation each get one confirm round",
                         "A review or judge order asks closed questions",
                         "the fixed list of earlier H, each with its input and expected result")

    def test_what_the_user_decides_items(self):
        body = section(self.text, "## What the user decides")
        self.assert_line(body, "loosens a control by even one line")
        self.assert_line(body, "whether it loosens or tightens has not been checked")
        self.assert_line(body, "a new device chosen from two or three options")
        self.assert_line(body, "and says so in its report")

    def test_user_decides_item_holds_the_cited_rule_question_sentence(self):
        body = [line for line in section(self.text, "## What the user decides") if line.strip()]
        self.assertEqual(6, len(body))
        self.assert_line(body, "The user decides a change in the meaning of a clause in a rules document.",
                         "named after the order (see Closing an Order in the devenv plugin's docs/reference.md) that shows the whole line")

    def test_running_lanes_items(self):
        body = section(self.text, "## Running lanes, costly checks, records")
        self.assert_line(body, "Do not send a running lane an instruction that changes its scope", "written with its time in", "`main-<order>.md`")
        self.assert_line(body, "differs from the number sent", "not confirmed")
        self.assert_line(body, "write the cause of each failure line")
        self.assert_line(body, "A registry row states the status of a result only", "is for an order that is sealed and not closed",
                         "records debt", "at most three related results", "`Completed`", "`Superseded`")
        self.assert_line(body, "on the result lines of a return and on the lines that tell the user something is done, passed or fixed",
                         "Say done only after")

    def test_cap_close_rule_is_clean(self):
        self.assertEqual(cap_close_problems(self.text), [])


class CapCloseMutations(unittest.TestCase):
    def setUp(self):
        self.text = read(SCOPE)

    def test_a_review_in_place_of_goal_review(self):
        mutated = self.text.replace(CAP_OPEN, CAP_OPEN.replace("of a goal review", "of a review"))
        self.assertNotEqual(mutated, self.text)
        self.assertTrue(cap_close_problems(mutated))

    def test_after_implementation_sentence_appended_to_the_line(self):
        sentence = " A review after implementation that is left with H at the cap is closed by the main session with the handling table."
        lines = self.text.split("\n")
        i = next(i for i, line in enumerate(lines) if "handling table" in line)
        lines[i] += sentence
        self.assertTrue(cap_close_problems("\n".join(lines)))

    def test_after_implementation_sentence_added_as_a_new_line(self):
        sentence = "- A review after implementation that is left with H at the cap is closed by the main session with the handling table."
        self.assertTrue(cap_close_problems(self.text.rstrip("\n") + "\n" + sentence + "\n"))

    def test_not_closed_line_removed(self):
        mutated = "\n".join(line for line in self.text.split("\n") if NOT_CLOSED not in line)
        self.assertNotEqual(mutated, self.text)
        self.assertTrue(cap_close_problems(mutated))


class ReviewDefinitions(RuleTestCase):
    HEADING = "## Findings across rounds"

    def test_section_once_before_worker_rules(self):
        for path in REVIEW_DEFS:
            lines = read(path).split("\n")
            self.assertEqual(sum(1 for line in lines if line == self.HEADING), 1, path.name)
            self.assertLess(lines.index(self.HEADING), lines.index("## Worker rules"), path.name)

    def test_section_is_two_paragraph_lines_and_no_list(self):
        for path in REVIEW_DEFS:
            body = [line for line in section(read(path), self.HEADING) if line.strip()]
            self.assertEqual(len(body), 2, path.name)
            self.assertFalse(any(line.startswith(("- ", "* ")) for line in body), path.name)

    def test_section_sentences(self):
        for path in REVIEW_DEFS:
            body = section(read(path), self.HEADING)
            self.assert_line(body, *TAGS, "the same function or the same branch of a decision", "When unsure between")
            self.assert_line(body, "`(adds a condition)`")

    def test_section_text_same_in_all_three(self):
        bodies = {path.name: section(read(path), self.HEADING) for path in REVIEW_DEFS}
        self.assertEqual(len({tuple(body) for body in bodies.values()}), 1, bodies.keys())

    def test_executor_family_has_no_same_cause_tag(self):
        for path in EXECUTOR_DEFS:
            self.assertNotIn("[H same cause]", read(path), path.name)


class SecondJudgmentDefinition(RuleTestCase):
    FINDINGS = "## Findings across rounds"

    def setUp(self):
        self.text = read(FILES / "agents" / "judge-med.md")
        self.lines = self.text.split("\n")

    def test_the_body_holds_the_read_list_the_three_questions_and_the_two_severities(self):
        for heading in ("## What you read", "## What you ask", "## What you report"):
            self.assertEqual(self.lines.count(heading), 1, heading)
        asked = section(self.text, "## What you ask")
        for line in ("1. Does an input that was blocked before now pass?",
                     "2. Does a legitimate input that used to pass now fail, with no way around it?",
                     "3. Does a decision of the user or a clause the order quotes break?"):
            self.assertIn(line, asked)
        self.assert_line(asked, "4. The one question of this unit")
        self.assert_line(section(self.text, "## What you read"),
                         "Do not read the verdict of the other review lane of this unit",
                         "In a confirm round, read only your own verdict of the earlier round")
        self.assert_line(section(self.text, "## What you report"), "Only H and M",
                         f"`H n {MIDDLE_DOT} M n {MIDDLE_DOT} L 0`")
        self.assertLessEqual(len(self.lines), 60)

    def test_everything_from_the_findings_section_on_equals_the_final_judge(self):
        # An intended coupling: the shared return rules stay one text. When the two definitions are made to differ
        # on purpose, release this test and say why in a comment here.
        final = read(FILES / "agents" / f"{JUDGE_MAX}.md")
        self.assertEqual(final[final.index(self.FINDINGS):], self.text[self.text.index(self.FINDINGS):])


if __name__ == "__main__":
    unittest.main()
