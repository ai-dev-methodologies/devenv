"""Contract tests for the lean, lean-off and cycle skills (wording the hooks and the rules layer rely on).

Frontmatter and the wrapper form of script calls are checked for every skill in test_docs.SKILL_SCRIPTS;
this file makes sure every skill folder is in that table and checks what each skill body must say.
"""
import importlib.util
import re
import unittest
from pathlib import Path

import test_docs

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
LEAN = SKILLS / "lean" / "SKILL.md"
LEAN_OFF = SKILLS / "lean-off" / "SKILL.md"
CYCLE = SKILLS / "cycle" / "SKILL.md"
CROSS_VERIFY = SKILLS / "cross-verify" / "SKILL.md"
STATE_CALL = test_docs.SCRIPT_PREFIX + "devenv_state.py"
# Any call that turns lean off, however it is spaced.
OFF_CALL = re.compile(r"devenv_state\.py\s+lean\s+off(\s|$)")
OFF_LINE = ("!`" + STATE_CALL + " lean off --cwd ${CLAUDE_PROJECT_DIR} " + test_docs.PY_OPTION + "`")

# Traces of one person's setup that must not reach the generic skills (split so this file never matches).
TRACES = [
    re.compile("Asia/" + "Seoul"),
    re.compile(r"\b20[0-9]{2}-[0-9]{2}-[0-9]{2}\b"),
    re.compile("[\uac00-\ud7a3]"),  # the skills are written in English
    re.compile("explorer" + "-low|executor" + "-(med|high|max)|reviewer" + "-(high|xhigh)|judge" + "-max"),
    re.compile("doc" + "-reviewer|delegate" + "-first"),
    re.compile("fa" + "ble|myth" + "os", re.I),
    re.compile("wait" + "_runner|ralp" + "lan|lean" + "-mode\\.json"),
]


def rules_layer():
    spec = importlib.util.spec_from_file_location("rules_layer", ROOT / "scripts" / "rules_layer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def body(text):
    return text.split("\n---\n", 1)[1]


def flat(text):
    """The text with every run of whitespace as one space, so wrapped sentences still match."""
    return " ".join(text.split())


class SkillFolderTests(unittest.TestCase):
    def test_every_skill_folder_has_a_row_in_the_skill_table(self):
        folders = {p.parent.name for p in SKILLS.glob("*/SKILL.md")}
        self.assertEqual(set(), folders - set(test_docs.SKILL_SCRIPTS))

    def test_every_description_is_300_characters_or_fewer(self):
        for path in sorted(SKILLS.glob("*/SKILL.md")):
            with self.subTest(skill=path.parent.name):
                fields = test_docs.frontmatter(test_docs.read(path))
                self.assertIsNotNone(fields, "no frontmatter block")
                self.assertTrue(fields.get("description"))
                self.assertLessEqual(len(fields["description"]), 300)

    def test_new_skills_carry_no_personal_traces(self):
        for path in (LEAN, LEAN_OFF, CYCLE, CROSS_VERIFY):
            for n, line in enumerate(test_docs.read(path).splitlines(), 1):
                for rx in TRACES:
                    with self.subTest(file=path.parent.name, line=n, pattern=rx.pattern):
                        self.assertIsNone(rx.search(line), f"{path.parent.name}:{n}: {line}")


class LeanSkillTests(test_docs.Base):
    @classmethod
    def setUpClass(cls):
        cls.raw = test_docs.read(LEAN)
        cls.text = flat(cls.raw)

    def test_on_status_and_session_option_use_the_state_script(self):
        self.has(STATE_CALL + " lean on --cwd ${CLAUDE_PROJECT_DIR} " + test_docs.PY_OPTION)
        self.has(STATE_CALL + " lean on --cwd ${CLAUDE_PROJECT_DIR} --session ${CLAUDE_SESSION_ID} "
                 + test_docs.PY_OPTION)
        self.has(STATE_CALL + " lean status --cwd ${CLAUDE_PROJECT_DIR} --session ${CLAUDE_SESSION_ID} "
                 + test_docs.PY_OPTION)
        self.matches(r"(?i)never write the state file with the Write or Edit tool")

    def test_lean_has_no_off_call_and_points_the_user_at_lean_off(self):
        self.assertIsNone(OFF_CALL.search(self.raw), "the lean skill must not run the off command")
        self.has("the user types `/devenv:lean-off` themselves")

    def test_no_argument_turns_lean_on_for_this_project(self):
        self.matches(r"(?i)With no argument, this skill turns lean mode on for this project")

    def test_argument_table_rows(self):
        on = STATE_CALL + " lean on --cwd ${CLAUDE_PROJECT_DIR} " + test_docs.PY_OPTION
        session = (STATE_CALL + " lean on --cwd ${CLAUDE_PROJECT_DIR} --session ${CLAUDE_SESSION_ID} "
                   + test_docs.PY_OPTION)
        status = (STATE_CALL + " lean status --cwd ${CLAUDE_PROJECT_DIR} --session ${CLAUDE_SESSION_ID} "
                  + test_docs.PY_OPTION)
        rows = {}
        for line in body(self.raw).splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if line.startswith("|") and len(cells) == 3 and not set(cells[0]) <= set("-"):
                rows[cells[0]] = cells[1:]
        self.assertIn("nothing, or `on`", rows)
        self.assertEqual(f"`{on}`", rows["nothing, or `on`"][1])
        self.assertIn("`session` or `on session`", rows)
        self.assertEqual(f"`{session}`", rows["`session` or `on session`"][1])
        self.assertIn("`status`", rows)
        self.assertEqual(f"`{status}`", rows["`status`"][1])
        self.assertRegex(rows["`status`"][0], r"(?i)turns nothing on")
        off = [cells for key, cells in rows.items() if "`off`" in key]
        self.assertEqual(1, len(off), rows)
        self.assertIn("`/devenv:lean-off`", off[0][0])
        self.assertNotIn("devenv_state.py", off[0][1])
        self.assertFalse([k for k in rows if "nothing" in k and k != "nothing, or `on`"], rows)

    def test_on_answer_names_scope_project_and_the_off_skill(self):
        self.matches(r"(?s)After turning it on, answer in one line with the scope.{0,200}?`\$\{CLAUDE_PROJECT_DIR\}`"
                     r".{0,300}?`/devenv:lean-off`")

    def test_argument_hint_and_description(self):
        fields = test_docs.frontmatter(self.raw)
        self.assertEqual('"[on | session | status]"', fields.get("argument-hint"))
        self.assertRegex(fields["description"], r"(?i)with no argument it turns lean mode on for this project")
        self.assertLessEqual(len(fields["description"]), 300)

    def test_protected_items_are_never_shortened_or_reworded(self):
        self.matches(r"Code, commands, paths, error messages, numbers and negations are never shortened or"
                     r"\s+reworded\.")

    def test_short_report_cap_exceptions(self):
        self.matches(r"(?s)Besides what the user must be told, only two things are exempt from the short report"
                     r"\s+cap: security warnings and the\s+confirmation block before an irreversible action\. Write"
                     r"\s+both in full sentences\.")
        self.assertNotRegex(self.raw, r"(?m)^Only two things are exempt")
        self.matches(r"The 30-line return gate for subagents has no exceptions\.")

    def test_what_the_user_must_be_told_is_outside_the_line_caps(self):
        self.matches(r"(?s)\*\*What the user must be told is never capped\.\*\* Lean's report line caps do not"
                     r"\s+apply to items that need the user's input, to the answer to what the user asked, or to"
                     r"\s+the progress table the user's own rules require in every report\. Lean never summarizes"
                     r"\s+or drops them\. When two sentences of these rules conflict, this exception wins\.")

    def test_a_progress_question_asks_for_the_table(self):
        self.matches(r"(?s)A turn in which the user asks about progress, status or remaining work counts as"
                     r"\s+asking for the table: answer it with the full table of remaining work\.")
        self.assertNotIn("only when the user asks or a batch ends", self.text)

    def test_progress_line_form(self):
        self.matches(r"(?s)one line per lane whose state changed, in the form\s+"
                     r"`lane · result · next · expected completion`")

    def test_expected_completion_without_a_measured_duration(self):
        self.matches(r"(?s)When there is no measured duration to base an expected completion on, write\s+"
                     r"`expected completion: unknown \(no measured duration yet\)`; never invent an estimate\.")

    def test_a_return_asks_for_a_file_only_from_an_agent_that_can_write_one(self):
        text = flat(self.text)
        self.assertIn("Ask every agent for a return of 30 lines or fewer with verdict, result and next action. "
                      "Ask for the full text as a file path only from an agent that can write one: its "
                      "definition's `tools` list holds Write, Edit or Bash, or the definition has no `tools` list "
                      "(every tool). An agent whose `tools` list names read tools only returns its core and writes "
                      "no file.", text)
        self.assertNotIn("next action, and the full text as a file path", text)

    def test_a_refused_lane_write_is_written_to_the_verdict_file_by_the_main_session(self):
        text = flat(self.text)
        self.assertIn("never write a review verdict out again with Write", text)
        self.assertIn("when a lane's write of its verdict file is refused, write the text it returns between "
                      "`--- verdict ---` and `--- end ---` to the verdict file as it came, without a change, and "
                      "record that file with `review record <dir> <verdict file>` and no `--from-file`", text)

    def test_enforcement_section_states_what_is_blocked_and_what_is_not(self):
        self.has("## What the hooks enforce")
        self.matches(r"(?s)Read of a large text file.{0,200}?is refused")
        self.matches(r"(?s)Bash output over the limit is replaced")
        self.matches(r"(?s)A subagent return longer than 30 lines is blocked")
        self.matches(r"(?s)What the hooks do not cover:.{0,300}?tools whose output format is not documented")
        self.has("## lean-limits")


class LeanUsageDocsTests(unittest.TestCase):
    """Every reader-facing guide states the current usage: no argument turns lean on."""

    def test_guides_use_the_new_lean_usage(self):
        for path in (ROOT / "docs" / "reference.md", ROOT / "docs" / "reference.ko.md", ROOT / "docs" / "article.md",
                     ROOT / "docs" / "article.ko.md"):
            text = test_docs.read(path)
            with self.subTest(file=path.name):
                self.assertNotIn("`/devenv:lean on", text)
                for usage in ("`/devenv:lean`", "`/devenv:lean status`", "`/devenv:lean session`",
                              "`/devenv:lean-off`"):
                    self.assertIn(usage, text)


class LeanOffSkillTests(test_docs.Base):
    @classmethod
    def setUpClass(cls):
        cls.raw = test_docs.read(LEAN_OFF)
        cls.text = flat(cls.raw)

    def test_one_bang_line_turns_lean_off_without_redirection(self):
        bang = [line for line in body(self.raw).splitlines() if line.startswith("!`")]
        self.assertEqual([OFF_LINE], bang)
        self.assertNotIn(">", bang[0])

    def test_reports_the_result_in_one_line(self):
        self.matches(r"(?i)report the result in one line")


class CycleSkillTests(test_docs.Base):
    @classmethod
    def setUpClass(cls):
        cls.raw = test_docs.read(CYCLE)
        cls.text = flat(cls.raw)
        cls.rules = rules_layer()

    def test_override_points_match_the_rules_layer(self):
        rows = re.findall(r"^\| `([a-z-]+)` \|", self.raw, re.M)
        self.assertEqual(list(self.rules.CYCLE_IDS), rows)
        self.has("~/.claude/devenv.local.md")
        self.has("<toplevel>/.claude/devenv.local.md")
        self.has(self.rules.OUTSIDE_WARNING)
        self.has("/devenv:doctor init-project")
        self.has("`.claude/devenv.local.md` in `.gitignore`")

    def test_steps_run_once_in_order_without_re_review(self):
        self.matches(r"(?s)PLAN.{0,400}?CRITIC.{0,400}?EXECUTE.{0,400}?VERIFY")
        self.matches(r"(?s)one planner run.{0,600}?one critic lane.{0,600}?no re-review after the revision")
        self.matches(r"(?is)one adversarial verify pass.{0,300}?only H findings")

    def test_roles_map_to_agent_type_model_and_effort(self):
        self.has("| Role | Agent type | Model | Effort |")
        for role in ("planner", "critic", "executor", "verifier"):
            with self.subTest(role=role):
                self.matches(r"^\| " + role + r" \| `general-purpose` \| `[a-z]+` \| `[a-z]+` \|", self.raw, re.M)
        self.matches(r"(?i)a rules layer may replace the agent type, model or effort of any role")
        self.matches(r"(?i)every agent call names model and effort explicitly")

    def test_finding_format_and_evidence(self):
        self.has("`{severity, claim, evidence, location}`")
        self.matches(r"(?s)`evidence` is the command that was run and its output, or the quoted line and"
                     r"\s+its call path")

    def test_unsupported_h_is_counted_as_m_and_kept_verbatim(self):
        self.matches(r"(?s)An H without evidence counts as M and is not fixed")
        self.matches(r"(?s)`Unsupported H` list.{0,40}?word for word")
        self.matches(r"(?s)security or data-loss H.{0,120}?top of the report.{0,40}?even when it is downgraded")

    def test_role_return_rules(self):
        for phrase in (
            "The last message is the deliverable.",
            "Never end on a message without content.",
            "Stay within the line limit the order sets.",
            "Do not run anything in the background; return as soon as the work is done.",
            "Line 2 is `H n · M n · L n`.",
            "Every finding has the four fields.",
            "A return carries at most 10 findings.",
            "When the order has a line `Verdict file: <path>`, write the whole verdict to that one file",
            "Only that field triggers the file; a path elsewhere in the order does not.",
            "To keep a critic's or verifier's verdict in a file, the order holds one line `Verdict file: <path>`.",
            "Return the list of changed files and each verification command with its result.",
        ):
            with self.subTest(phrase=phrase):
                self.has(phrase)
        self.assertNotIn("names a report file", self.text)
        self.assertNotIn("the report file the order names", self.text)

    def return_rules(self):
        return self.text.split("## Role return rules", 1)[1].split("## Recording each verdict", 1)[0]

    @staticmethod
    def definition_return(name):
        text = test_docs.read(ROOT / "baseline" / "files" / "agents" / name)
        return text.split("\n## Return\n", 1)[1]

    def test_review_return_rules_carry_the_closing_lines_and_not_only_the_path(self):
        rules = self.return_rules()
        self.assertNotIn("return only line 1, line 2 and the path.", rules)
        for phrase in (
            "Line 1 is `Additional instructions received: n`",
            "then the two closing lines",
            "`Key decision and why: <the main choice you made and its reason>`",
            "`Order wrong or better way: <where the order was wrong, or a better way to its goal; none if neither>`",
            "(inferred)",
            "(unverified)",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, rules)

    def test_review_return_rules_give_the_refused_write_path_with_both_markers(self):
        rules = self.return_rules()
        for phrase in (
            "with Bash",
            "`cat > <path> <<'DEVENV_VERDICT_EOF'`",
            "put the whole verdict in the return, unchanged, between a line `--- verdict ---` and a line "
            "`--- end ---`; the main session writes that text to the verdict file",
            "Never run `review record`",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, rules)

    def test_a_structure_review_lane_writes_no_verdict_file(self):
        rules = self.return_rules()
        self.assertIn("A lane whose `Verdict file:` key ends with `-structure` writes no file: it returns the "
                      "whole verdict as its last message, and the main session records it with "
                      "`review record --from-file`.", rules)
        self.assertIn("The order that `review record`'s `next:` line gives decides this, ahead of the lines above, "
                      "and its first line is the one that `next:` line names, not "
                      "`Additional instructions received`.", rules)
        self.assertIn("is held to that section, except a `-structure` lane (below)", self.text)

    def test_a_second_judgment_lane_has_its_verdict_line(self):
        self.assertIn("line 3 is the verdict (pass / needs changes / reject)", self.return_rules())

    def test_a_type_with_a_return_section_is_held_to_it(self):
        self.assertIn("A review type whose agent definition has a `## Return` section is held to that section",
                      self.return_rules())

    def test_return_rules_use_the_pieces_the_definitions_fix(self):
        rules = self.return_rules()
        for name in ("reviewer" + "-high.md", "judge" + "-xhigh.md"):
            definition = self.definition_return(name)
            for piece in ("`--- verdict ---`", "`--- end ---`", "`H n \u00b7 M n \u00b7 L n`",
                          "`Additional instructions received: n`", "`Key decision and why:",
                          "`Order wrong or better way:", "DEVENV_VERDICT_EOF", "(adds a condition)"):
                with self.subTest(definition=name, piece=piece):
                    self.assertIn(piece, definition)
        for piece in ("`--- verdict ---`", "`--- end ---`", "`H n \u00b7 M n \u00b7 L n`",
                      "`Additional instructions received: n`", "`Key decision and why:",
                      "`Order wrong or better way:", "DEVENV_VERDICT_EOF", "(adds a condition)"):
            with self.subTest(piece=piece):
                self.assertIn(piece, rules)

    def test_the_count_limit_lists_h_first_and_keeps_every_finding_in_the_verdict_file(self):
        self.assertIn("A return carries at most 10 findings. A return lists H first and gives only the count of "
                      "the findings beyond the tenth; every finding stays in the verdict file, or in the text that "
                      "replaces a refused write.", self.return_rules())

    def test_a_fix_that_adds_a_condition_keeps_its_mark_and_the_method_mark_follows(self):
        rules = self.return_rules()
        self.assertIn("In every round, when a fix sentence you write creates a condition the order did not have, "
                      "end that sentence with `(adds a condition)`.", rules)
        self.assertIn("A fix sentence you end with `(adds a condition)` keeps that mark at its own end; when that "
                      "sentence is the last one on a finding line, the method mark follows it and stays last on "
                      "the line.", rules)

    def test_lean_sends_back_an_unmarked_return_and_exempts_the_short_verdict_return(self):
        rules = self.return_rules()
        self.assertIn("While lean mode is on, a return with none of these marks is sent back once when the "
                      "type's definition asks for them (the baseline definitions do); a return that holds only "
                      "line 1, line 2, the verdict line of a judgment lane and the verdict file path needs none.",
                      rules)
        self.assertNotIn("never checks their format", self.text)
        self.has("sends back a return of a type whose definition asks for the check marks when it holds none of them")

    def test_an_order_equivalent_closing_line_and_an_end_line_come_with_the_closing_pair(self):
        self.assertIn("If the order asks for a line with the same meaning, that line is the closing line. A "
                      "closing line the order fixes for the end goes before the closing lines.",
                      self.return_rules())

    def test_what_did_not_fit_is_said_and_background_work_is_finished(self):
        rules = self.return_rules()
        self.assertIn("If something does not fit, say what you left out.", rules)
        self.assertIn("Never leave work running in the background when you return.", rules)

    def test_without_a_verdict_file_line_no_file_is_written(self):
        self.assertIn("Without a `Verdict file:` line, write no file and return the findings as above.",
                      self.return_rules())

    def test_the_heredoc_body_is_text_for_a_review_type_with_a_return_section(self):
        self.assertIn("For a review type whose agent definition has a `## Return` section, backticks and script "
                      "names in the body are text, not commands: the hook judges the target path only, unless the "
                      "body also names a guarded path.", self.return_rules())

    def test_the_judgment_line_is_in_the_file_and_in_the_short_return(self):
        rules = self.return_rules()
        self.matches(r"write the whole verdict to that one file with Bash \(line 1, line 2, the verdict line of a "
                     r"judgment lane, every finding", rules)
        self.matches(r"and return only line 1, line 2, the verdict line of a judgment lane and the path, then the "
                     r"two closing lines", rules)

    def test_each_verdict_is_recorded_before_the_next_review_of_its_file(self):
        self.has("devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_rounds.py record <toplevel> <verdict file> "
                 "--py ${user_config.python}")
        self.matches(r"(?s)Agent gate refuses.{0,200}?not recorded")
        self.assertIn("Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_rounds.py *)", self.raw.split("---")[1])
        self.matches(r"(?s)Before round <N\+1>, the Agent gate runs.{0,200}?exempt")

    def test_rows_the_engine_reads_name_their_line_formats(self):
        rows = {m.group(1): m.group(0) for m in re.finditer(r"^\| `([a-z-]+)` \|.*$", self.raw, re.M)}
        for needle in ("`rounds: <n>`", "`Verdict file: <path>`", "user layer", "only lower"):
            self.assertIn(needle, rows["review-rounds"])
        for needle in ("`command: <command line>`", "`Order file: <absolute path>`", "both layers"):
            self.assertIn(needle, rows["dispatch-check"])
        for needle in ("`<task>-<model>-<effort>`", "Agent gate", "without a name"):
            self.assertIn(needle, rows["naming"])
        self.assertNotIn("not checked", rows["naming"])

    def test_lane_ledger_section_names_done_pending_and_table(self):  # dogfood 2 M-D
        for needle in ("## Lane ledger", "lane_ledger.py done", "lane_ledger.py pending", "lane_ledger.py table",
                       "background"):
            with self.subTest(needle=needle):
                self.has(needle)
        allowed = test_docs.frontmatter(self.raw).get("allowed-tools")
        self.assertIn("Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/lane_ledger.py *)",
                      test_docs.allowed_rules(allowed))


if __name__ == "__main__":
    unittest.main()
