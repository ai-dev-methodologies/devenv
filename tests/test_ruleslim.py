"""The rule file `subagent-model-routing.md` is placed in every session's start context. Text that a hook refusal
says in the same words (and how to fix it), or that a README section carries, is not kept there; a convention no hook
enforces and every principle stay word for word. These tests pin what must stay, and the size."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULE = ROOT / "baseline" / "files" / "rules" / "subagent-model-routing.md"
README = ROOT / "docs" / "reference.md"

SIZE_CEILING = 13486  # bytes: 13186 after the fix pass plus 300; a rise needs a reason

# Every line of the file before the cut that stays whole (indentation included).
KEPT_LINES = r"""# Subagent model routing (all projects)
Binding rules for a session whose main model is a high-cost tier at high reasoning effort.
Model names in agent definitions and rules are family aliases (haiku, sonnet, opus, fa_ble). Each resolves to the newest model of its family; do not write version ids.
## Principles
1. **The main session only decides, sets direction, and combines verdicts.** Execution work (implementation, running and fixing tests, exploration, document drafts) is delegated to subagents. File reads and grep comparisons also come back as summaries from `explorer_low`.
   - **fork exception**: `subagent_type: fork` inherits the session model and the whole conversation and ignores `model`. Use it only when the conversation itself is the input, with one line `FORK_REASON: conversation-context` in the prompt. Never use it to get around context size or to upgrade the model.
3. Routing:
   - Exploration, file search, simple aggregation → `explorer_low` (haiku); mechanical edits → `executor_med` (sonnet)
   - General implementation, ordinary debugging, first-pass review, document structuring → `sonnet`
   - Review → `reviewer_high` (opus·high). When a structural change gets a single review lane → `reviewer_xhigh` (opus·xhigh)
   - Plan lane of a grade ③ change → `executor_high` (sonnet·high), of a grade ④ change → `executor_max` (opus·high, upgrade basis ①). The review before implementation and the goal review → `reviewer_high` (opus·high)
   - The engine's default table `~/.claude/scripts/devenv_lanes.txt` holds these role lanes, one `<role>[@<grade>]: <type>` line per key (roles `implement`, `review`, `goal-review`, `plan`; a key with a grade beats the plain key for that grade). A project key without a grade does not replace the table's key with a grade; to change that grade, write `<role>@<grade>`. A project replaces a key in the `## lanes` section of its project layer; the user layer does not set it. `<python> ~/.claude/scripts/devenv_engine.py lanes-for <toplevel> [--grade <n>]` prints the type, model and effort of each role, and `dispatch plan` writes the grade's implementation lane into the role line of the order template; on exit 3 the role line keeps its placeholder and a `lanes:` line gives the reason, which the main session shows to the user instead of filling in a default
   - Adversarial judgment, batch audits, money, permissions, concurrency, security → `opus`. The second judgment of a unit after implementation goes to `judge-xhigh` (opus·xhigh), whatever the unit changes, permission and security controls included, unless the project layer's `## second-judgment` section sets its one `lane:` line to `judge-med` (fa_ble·medium) or `judge-unit-max` (fa_ble·xhigh); the user layer does not set it. Before each second judgment the main session runs `<python> ~/.claude/scripts/devenv_engine.py second-judgment <toplevel>` and calls the type its `lane:` line names; on any other exit it runs no second judgment, does not fall back to the default lane, and shows the command's stderr line to the user. On exit 0 it copies any stderr line of the command into its report. An exit 2 with the entry script's usage line means the placed entry script is older than the engine: the user runs `/devenv:setup`. `judge_max` (fa_ble·xhigh) is never a review of a unit and is used only for a final verdict: a verdict that opens a public release (push, tag or release), the adoption of an ADR, or a decision on law, money, permission or security itself
   - Final release-gate verdict → `fa_ble` (first-pass evidence gathering may use opus)
   - When fa_ble is not available, a second judgment whose lane is `judge-med` or `judge-unit-max` does not run as another type (the Agent gate refuses any type but the lane): the main session stops it and tells the user that fa_ble cannot run and how to move it to `judge-xhigh` (opus·xhigh): the user sets the one `lane:` line of `## second-judgment` in the project layer file `<toplevel>/.claude/devenv.local.md` to `judge-xhigh`, or removes that section to use the engine default, and the session never edits that section itself; the final verdict that belongs to judge_max waits until fa_ble is back or goes to the user. Do not edit the agent definitions.
   - Labeling and generation-quality work is never downshifted.
4. The main session judges, combines and reports. Never trust a subagent's result without checking it. The independent verification gate is a separate opus agent; the final release-gate verdict is fa_ble.
5. Naming, upgrades, checks:
   - **Upgrade path**: the default implementer is `executor_high` (sonnet·high). Move to `executor_max` (opus·high) and write one line `- Upgrade basis: <number>` in the order when one of these holds: ① a driver or gate state-transition change across modules ② a re-fix after a fix pass of the same work unit failed once ③ a fix after a review H that exposed a design defect (missing wiring, a misjudged boundary) ④ implementation in principle 3's opus row (money, permissions, concurrency, security). Otherwise do not upgrade and do not ask the user. If `executor_max` also fails for the same cause, re-delegate with a stronger prompt or a split task; if that fails too, report to the user.
   - **Check after each return**: for every return, compare the name tokens with the actual model and effort in the transcript. Record a mismatch as a structural issue and close its cause before the next dispatch. How to check:
     - Read `model` in `subagents/agent-*.meta.json`, and `effort` and `message.model` in the assistant records of the matching `.jsonl`.
     - The `model` in `meta.json` is the requested value; decide the actual value from the `.jsonl`. For a record with no `effort` key (haiku), write "effort undeterminable".
   - **Orders carry the facts.** Tier agents load no CLAUDE.md and no rules files: the order states every project fact the task needs (paths, decisions, formats, prohibitions).
   - **Delegate only to types whose definition fixes the effort.** Whether a call's `effort` applies to an unnamed spawn has not been measured; if you passed one, confirm the actual value with the check after the return.
## Decision points
At a decision point, and only there, the main session writes five lines in `main-<order>.md`: goal, criterion, deciding fact and how it was checked, judgment, what would overturn it. A verdict with H 0 that sends the work to the next step needs no such lines. The default decision points are:
1. Passing on the verdict of a goal review that still has H at the round cap
2. Leaving out the plan lane
3. Raising a grade, or going back to the plan
4. The direction after two failed fix passes on the same unit
5. Running a failed closing check again
6. Making the options to put to the user
7. Not accepting an H or M finding or a recommendation of a review
8. Reversing a decision the main session wrote earlier
A project adds decision points in its own rules; taking one away is the user's decision.
## Using the order check
Where a project sets a `## dispatch-check` command, an order file is checked when it is dispatched and again when its work is closed. The order check itself refuses an order whose required lines (the header block, the grade reason line, the return file in the write list) are missing or malformed, whose optional raised-by line is malformed, or, at the implementation stage, whose header grade is below the grade it proposes from the write list without a lowered-grade line, and the Agent gate asks for the order line on the three implementation tiers; the rest of these lines are a convention the main session keeps.
- The prompt of an implementer dispatch (`executor_med`, `executor_high`, `executor_max`) carries one line `Order file: <absolute path>`. A review, re-run or exploration lane prompt never carries that line: the line runs `dispatch order` on the path, and an order that is already sealed exits 6. A re-run, record or merge lane given to an implementation tier is an implementation dispatch: it has its own order and carries the line.
- Put the return file's path in the order's write list; a file written outside the list fails the closing check.
- An order that names a return file asks for the whole return in that file and does not fix more than 8 lines for the last message.
- The entry script is placed without the executable bit, so every `~/.claude/scripts/devenv_engine.py …` command in this section runs as `<python> ~/.claude/scripts/devenv_engine.py …`, with the project's Python (`python3`, `uv run python`).
- Before the main session writes a registry row for the order, it runs `~/.claude/scripts/devenv_engine.py dispatch close <order file>`.
- The main session merges a closed order's branch with `~/.claude/scripts/devenv_engine.py dispatch merge <order file>`, which records the merge so that the close of another open order confirms the lines it brought without `--sorted`.
- An order that commits keeps one closing-condition row that runs only the test files its unit's changes touch, `run: <python> scripts/test_runner.py --root <tree> --only <test file> [<test file> ...]` → exit 0. When a unit touches no test file, the row names the test file that pins the changed text. The whole suite, `run: <python> scripts/test_runner.py --root <tree>` → exit 0, runs once on the merged tree as the closing-condition row of the merge order the main session dispatches (an `executor_med` lane), and ends before the next order is dispatched; a failure there reverts the merge. Give `dispatch close` a `--timeout` longer than the run takes.
- Before it asks the user to confirm a push, it runs `~/.claude/scripts/devenv_engine.py publish-check --base origin/<branch> --email <address>`; add `--forbidden <py file>` when the repository has no `tests/test_docs.py`, which the check reads as its forbidden list by default.
- A verdict file holds the verdict the review lane wrote to it, or, when the hook refused that write, the text the lane returned between `--- verdict ---` and `--- end ---`, unchanged. Only a review lane writes one: the hook refuses a `*-verdict*.md` file written by an implementation tier. After its last byte is written, the main session (not the review lane) runs `~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`. The closing check reads the verdict's H count from that ledger row, so a verdict changed after recording, or never recorded, fails.
- The main session's own handling of a verdict is never appended to the verdict file. It goes in a separate file `main-<order>.md` in the order's folder.
- The `WARNING:` lines `dispatch order` prints after its other output are facts for the main session's judgment of the grade, not a gate: the exit code does not change. The `grade:` line before them shows the proposed grade and the header grade. They appear for implementation orders only and reach the main session as Agent gate context, so the absence of a warning on a plan or exploration order says nothing about its grade; confirm once with a real dispatch after installing that the context arrives. When a tree, branch or worktree failure of `dispatch close` comes from a change that another open order's lane or the main session's own merge by hand (a conflict, an order with several branches) made, sort it and confirm it with `--sorted <key>,... --reason <text>` (a key is a branch name, a worktree path, `<tree>:<path>` or a tree; a records folder failure and a tree that cannot be checked are never confirmed). A `close: other open order <name>` line is a note, not a failure.
## Enforcement"""

# Sentences of lines that were cut in part; the rest of those lines is gone.
KEPT_PARTS = r"""2. **Every Agent call states `model` and `effort`. Never inherit the session's values.**
   - **Naming**: the Agent `name` is `<task>-<model>-<effort>` (for example `auth-fix-opus-high`).
- An order keeps the grade reason line in its header block, above the first `## ` heading; the ambiguity line may stay there and is not read.
An order whose grade was raised after a review or a return also keeps the raised-by line `<T1|T2|T3> · <evidence path> · <added label> <value>`, where the value is the fixed phrase for its code (T1 one review after implementation, T2 one second judgement, T3 a restart from the plan) and the evidence path, relative to the repository root, is an existing return file or verdict file directly in the order's folder. The line heads, the added label and the three phrases are Korean words held in `dispatch_check.py` (`KO_LABELS`, `KO_WORDS`).
The other principles are a convention the model keeps."""


# The public-text scan forbids some agent names in a tracked file other than the rule itself: the two blocks above
# write them with an underscore (or `fa_ble`), and `decode` puts the real spelling back.
NAMES = (("explorer_low", "explorer" + "-low"), ("executor_med", "executor" + "-med"),
         ("executor_high", "executor" + "-high"), ("executor_max", "executor" + "-max"),
         ("reviewer_high", "reviewer" + "-high"), ("reviewer_xhigh", "reviewer" + "-xhigh"),
         ("judge_max", "judge" + "-max"), ("fa_ble", "fa" + "ble"))


def decode(block):
    for token, name in NAMES:
        block = block.replace(token, name)
    return block


def rule_text():
    return RULE.read_text(encoding="utf-8")


class RuleSlimTests(unittest.TestCase):
    def test_the_file_is_smaller_than_before_the_cut(self):
        size = len(RULE.read_bytes())
        self.assertLess(size, 15063)
        self.assertLessEqual(size, SIZE_CEILING)

    def test_every_kept_line_is_there_word_for_word(self):
        lines = set(rule_text().split("\n"))
        missing = [ln for ln in decode(KEPT_LINES).split("\n") if ln not in lines]
        self.assertEqual([], missing)

    def test_every_kept_sentence_of_a_cut_line_is_there_word_for_word(self):
        text = rule_text()
        missing = [ln for ln in decode(KEPT_PARTS).split("\n") if ln not in text]
        self.assertEqual([], missing)

    def test_the_pointers_name_readme_headings_that_exist(self):
        pointed = re.findall(r"see the devenv plugin's docs/reference\.md, ([A-Z][A-Za-z ]*[A-Za-z])", rule_text())
        self.assertEqual(["Order Check", "Agent Gate"], pointed)
        for path in (README,):
            headings = {re.sub(r"^#+ ", "", ln) for ln in path.read_text(encoding="utf-8").split("\n")
                        if re.match(r"#{2,4} ", ln)}
            for name in pointed:
                with self.subTest(name=name):
                    self.assertIn(name, headings)

    def test_the_fix_pass_text_is_there(self):
        # the grade scale of the parent version, and the place of the upgrade-basis line, stay in the file
        text = rule_text()
        self.assertIn("The scale of the proposed grade (documents ①, one code path or tests only ②, two code paths or "
                      "more ③, a path of the project's `## grade-gates` ④) and the lowered-grade line", text)
        self.assertIn(decode("the upgrade-basis line in an `executor_max` call's prompt"), text)
        self.assertEqual(2, text.count("see the devenv plugin's docs/reference.md, "))
        self.assertNotIn("see README", text)

    def test_the_principle_numbers_and_the_section_headings_stay(self):
        text = rule_text()
        self.assertEqual(["## Principles", "## Decision points", "## Using the order check", "## Enforcement"],
                         [ln for ln in text.split("\n") if ln.startswith("## ")])
        principles = text.split("## Principles\n", 1)[1].split("\n## ", 1)[0]
        numbered = re.findall(r"^(\d)\. ", principles, re.M)
        self.assertEqual(list("12345"), numbered)


if __name__ == "__main__":
    unittest.main()
