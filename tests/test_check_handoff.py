"""Specifies the new check_handoff.py behavior (spec sections 2, 5, 6, 7, 8, 9, 10, 14.1-14.5, 17.2-17.4,
18.1, 18.2, 18.4, 18.5).

Test names carry the review-verdict item id (M1, A3, ...). A negative test asserts the exit code and a
needle the message must carry (an item name, a field label, a section title), so a handoff that already
fails for an unrelated reason cannot turn a negative test green.
"""
import contextlib
import hashlib
import importlib.util
import inspect
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "scripts" / "check_handoff.py"
VALID = ROOT / "tests" / "fixtures" / "check" / "valid.md"
TEMPLATE = ROOT / "tests" / "fixtures" / "check" / "template.md"
PREVIOUS = ROOT / "tests" / "fixtures" / "check" / "previous.md"

STATE_FIELDS = ("Branch", "HEAD", "Uncommitted changes", "Unpushed commits", "Lockfile changed")
ITEM_KEYS = ("name", "does", "decision", "result", "done-when", "after-return")
SCHEDULED_KEYS = ("name", "does", "decision", "fires-at", "done-when", "after-return")


def load_checker():
    spec = importlib.util.spec_from_file_location("check_handoff_under_test", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_step(name, title):
    """The `read step:` line (hofpart) for the `## <title>` section of skills/handoff/steps/<name>."""
    path = ROOT / "skills" / "handoff" / "steps" / name
    lines = path.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"## {title}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return f"read step: {path} offset={start + 1} limit={end - start} ({title})"


STEP_SIZE = read_step("fix.md", "Step 5 size cap and long lines")
STEP_FAILS = read_step("fix.md", "Step 6 checker failures and warnings")
STEP_TRANSCRIPT = read_step("fix.md", "Step 6 transcript-based checks")
STEP_GATES = read_step("gates.md", "Step 5 After Handoff, Before Handoff, Reviews and next-step order")


def set_section(text, title, body, sep=True):
    """Replace the body of `## <title>`. body=None removes the body so the next heading follows directly."""
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.strip() == f"## {title}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    if body is None:
        mid = []
    else:
        mid = [""] + body.split("\n") + ([""] + ["---"] + [""] if sep else [""])
    return "\n".join(lines[: start + 1] + mid + lines[end:])


def without_section(text, title):
    """Remove `## <title>` and its body."""
    lines = text.split("\n")
    start = lines.index(f"## {title}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[:start] + lines[end:])


ORIGIN = "/home/u/.claude/handoffs/2026-11-08-retry-session.tmp · 2026-11-08"  # same as both fixtures
CONSTRAINTS = "edit src/sync.py only; keep the queue schema unchanged"  # same as both fixtures


def goal_section(origin=ORIGIN,
                 goal='Make the sync job survive timeouts without dropping events. User: "retry the sync job instead of dropping events"',
                 done="a 30s outage loses no events; `python -m unittest tests.test_sync` passes",
                 constraints=CONSTRAINTS, changes="none", omit=()):
    values = {"Origin": origin, "Goal": goal, "Done-when": done, "Constraints": constraints, "Changes": changes}
    return "\n".join(f"- **{k}:** {v}".rstrip() for k, v in values.items() if k not in omit)


CHANGE_1 = '2026-11-09 "also cover the queue" : sync job only → sync job and queue'
CHANGE_2 = '2026-11-10 "drop the queue again" : sync job and queue → sync job only'
SAMPLE_TOPLEVEL = "/home/u/sample-project"  # the Toplevel of both fixtures


def history_row(kind, text):
    """A valid history line of `kind` holding `text`, built here with hashlib (dated today)."""
    sep = " " + chr(0xB7) + " "
    return sep.join((date.today().isoformat(), f"{kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}", kind, text))


def store_history(home, rows, toplevel=SAMPLE_TOPLEVEL):
    """Append `rows` to the project history file under `home` (the one the checker reads when this file has no
    History line); its path is built here from the Toplevel value with hashlib."""
    digest = hashlib.sha1(toplevel.encode("utf-8")).hexdigest()[:8]
    path = home / ".claude" / "handoffs" / "history" / f"{Path(toplevel).name}-{digest}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write("".join(row + "\n" for row in rows))
    return path


KEPT = "entry of the previous handoff is neither here nor in the history file"  # the refusal of a lost earlier entry


def live_item(name="review-high", omit=(), item_id="a1b2c3d4", **override):
    values = {
        "name": f"{name} ({item_id})" if item_id else name,
        "does": "reviews the retry diff",
        "decision": "Add retry with backoff",
        "result": "/tmp/handoff-fixture/result.md",
        "done-when": "result.md exists and ends with DONE",
        "after-return": "fold the findings into the Decisions table",
    }
    values.update({k.replace("_", "-"): v for k, v in override.items()})
    keys = [k for k in ITEM_KEYS if k not in omit]
    out = []
    for i, key in enumerate(keys):
        out.append(("  - " if i == 0 else "    ") + f"{key}: {values[key]}")
    return "\n".join(out)


def scheduled_item(name="nightly-check", omit=(), **override):
    values = {
        "name": name,
        "does": "re-runs the flaky test at night",
        "decision": "Add retry with backoff",
        "fires-at": "02:00 KST daily",
        "done-when": "the cron run log shows a pass",
        "after-return": "close the flaky-test task",
    }
    values.update({k.replace("_", "-"): v for k, v in override.items()})
    keys = [k for k in SCHEDULED_KEYS if k not in omit]
    return "\n".join(("  - " if i == 0 else "    ") + f"{k}: {values[k]}" for i, k in enumerate(keys))


def state_section(
    branch="main",
    head="a1b2c3d",
    uncommitted="none",
    unpushed="none",
    lockfile="no",
    subagents=None,
    runners=None,
    scheduled=None,
    extra_lines=(),
):
    """subagents/runners/scheduled: None -> `none`; an item block -> list; "" -> empty value; False -> omitted."""
    def live(label, value):
        if value is None:
            return f"- **{label}:** none"
        if value == "":
            return f"- **{label}:**"
        return f"- **{label}:**\n{value}"

    lines = [
        f"- **Branch:** {branch}".rstrip(),
        f"- **HEAD:** {head}".rstrip(),
        f"- **Uncommitted changes:** {uncommitted}".rstrip(),
        f"- **Unpushed commits:** {unpushed}".rstrip(),
        f"- **Lockfile changed:** {lockfile}".rstrip(),
    ]
    if subagents is not False:
        lines.append(live("Live subagents", subagents))
    if runners is not False:
        lines.append(live("Live runners", runners))
    if scheduled is not False:
        lines.append(live("Live scheduled", scheduled))
    lines.extend(extra_lines)
    return "\n".join(lines)


def decisions_table(rows):
    head = "| What | Why | How |\n|---|---|---|"
    return "\n".join([head] + ["| " + " | ".join(r) + " |" for r in rows])


def setUpModule():
    """A developer's own CLAUDE_CONFIG_DIR must not make a test read the real configuration folder."""
    patch = mock.patch.dict(os.environ)
    patch.start()
    unittest.addModuleCleanup(patch.stop)
    os.environ.pop("CLAUDE_CONFIG_DIR", None)


class CheckerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.base = VALID.read_text(encoding="utf-8")

    def env(self, **extra):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                   HANDOFF_LOG=str(self.tmp / "runs.jsonl"))
        for name in ("CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER"):  # a developer's own session must not leak into a record
            env.pop(name, None)
        env.update(extra)
        return env

    def run_text(self, text, name="handoff.md", args=(), extra_env=None):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8", newline="\n")
        return subprocess.run(
            [sys.executable, str(CHECKER), str(path), *args],
            capture_output=True, text=True, encoding="utf-8", env=self.env(**(extra_env or {})),
        )

    def with_state(self, **kw):
        return set_section(self.base, "Session State", state_section(**kw))

    def assertPasses(self, proc, msg=None):
        self.assertEqual(proc.returncode, 0, msg or f"expected exit 0, got {proc.returncode}\n{proc.stdout}{proc.stderr}")

    def assertFailsWith(self, proc, *needles):
        self.assertEqual(proc.returncode, 1, f"expected exit 1, got {proc.returncode}\n{proc.stdout}{proc.stderr}")
        self.assertIn("[FAIL]", proc.stdout)
        low = proc.stdout.lower()
        for needle in needles:
            self.assertIn(needle.lower(), low, f"message lacks {needle!r}:\n{proc.stdout}")


class PositiveFixtureTest(CheckerCase):
    def test_positive_fixture_passes(self):
        proc = self.run_text(self.base)
        self.assertPasses(proc)
        self.assertIn("[PASS]", proc.stdout)

    def test_M1_live_items_none_for_both_fields_passes(self):
        self.assertPasses(self.run_text(self.with_state(subagents=None, runners=None)))

    def test_A3_runner_item_only_with_subagents_none_passes(self):
        text = self.with_state(subagents=None, runners=live_item("full-tests"))
        self.assertPasses(self.run_text(text))

    def test_A3_two_items_in_one_field_pass(self):
        items = live_item("review-high") + "\n" + live_item("review-low")
        self.assertPasses(self.run_text(self.with_state(subagents=items)))


class MarkerRemovalTest(CheckerCase):
    def test_marker_absent_does_not_fail_for_marker_reasons(self):
        self.assertNotIn("Auto-resume", self.base)
        proc = self.run_text(self.base)
        self.assertPasses(proc)
        low = (proc.stdout + proc.stderr).lower()
        self.assertNotIn("auto-resume", low)
        self.assertNotIn("marker", low)

    def test_marker_check_removed_from_module(self):
        mod = load_checker()
        for name in ("marker_failures", "MARKER_RE", "MARKER_PREFIX", "INSTRUCTION_WORDS"):
            self.assertFalse(hasattr(mod, name), f"{name} must be removed with the marker check (spec 2)")

    def test_legacy_marker_without_basis_does_not_fail(self):
        text = self.base.replace(
            "**Topic:** add retry with backoff to the sync job\n",
            "**Topic:** add retry with backoff to the sync job\n**Auto-resume:** yes · cwd=/tmp/proj\n",
        )
        self.assertIn("**Auto-resume:**", text)
        proc = self.run_text(text)
        self.assertPasses(proc)
        self.assertNotIn("marker", proc.stdout.lower())


class SessionStateTest(CheckerCase):
    def test_M1_empty_session_state_fails(self):
        text = set_section(self.base, "Session State", None)
        self.assertFailsWith(self.run_text(text), "Session State")

    def test_M1_blank_session_state_fails(self):
        text = set_section(self.base, "Session State", "", sep=False)
        self.assertFailsWith(self.run_text(text), "Session State")

    def test_M1_empty_field_value_fails(self):
        for label, kw in (
            ("Branch", "branch"),
            ("HEAD", "head"),
            ("Uncommitted changes", "uncommitted"),
            ("Unpushed commits", "unpushed"),
            ("Lockfile changed", "lockfile"),
        ):
            with self.subTest(field=label):
                proc = self.run_text(self.with_state(**{kw: ""}))
                self.assertFailsWith(proc, label)

    def test_M1_placeholder_field_value_fails(self):
        for label, kw in (
            ("Branch", "branch"),
            ("HEAD", "head"),
            ("Uncommitted changes", "uncommitted"),
            ("Unpushed commits", "unpushed"),
            ("Lockfile changed", "lockfile"),
        ):
            for value in ("TBD", "[branch name]", "<value>"):
                with self.subTest(field=label, value=value):
                    proc = self.run_text(self.with_state(**{kw: value}))
                    self.assertFailsWith(proc, label)

    def test_M1_missing_state_field_fails(self):
        for label in STATE_FIELDS:
            with self.subTest(field=label):
                lines = [
                    ln for ln in state_section().split("\n")
                    if not ln.startswith(f"- **{label}:**")
                ]
                text = set_section(self.base, "Session State", "\n".join(lines))
                self.assertFailsWith(self.run_text(text), label)

    def test_M1_live_subagents_without_live_runners_fails(self):
        text = self.with_state(subagents=live_item(), runners=False)
        self.assertFailsWith(self.run_text(text), "Live runners")

    def test_M1_live_runners_without_live_subagents_fails(self):
        text = self.with_state(subagents=False, runners=live_item("full-tests"))
        self.assertFailsWith(self.run_text(text), "Live subagents")

    def test_M1_old_live_background_work_field_fails(self):
        text = self.with_state(
            subagents=False,
            runners=False,
            extra_lines=("- **Live background work:** none",),
        )
        self.assertFailsWith(self.run_text(text), "Live")

    def test_M1_empty_live_field_value_fails(self):
        for label, kw in (("Live subagents", "subagents"), ("Live runners", "runners")):
            with self.subTest(field=label):
                proc = self.run_text(self.with_state(**{kw: ""}))
                self.assertFailsWith(proc, label)


class LiveItemTest(CheckerCase):
    def test_A3_missing_key_fails_for_subagents(self):
        for key in ITEM_KEYS:
            with self.subTest(key=key):
                text = self.with_state(subagents=live_item("review-high", omit=(key,)))
                self.assertFailsWith(self.run_text(text), "review-high" if key != "name" else "name")

    def test_A3_missing_key_fails_for_runners(self):
        for key in ITEM_KEYS:
            with self.subTest(key=key):
                text = self.with_state(runners=live_item("full-tests", omit=(key,)))
                self.assertFailsWith(self.run_text(text), "full-tests" if key != "name" else "name")

    def test_A3_missing_key_in_second_item_names_that_item(self):
        items = live_item("review-high") + "\n" + live_item("review-low", omit=("after-return",))
        proc = self.run_text(self.with_state(subagents=items))
        self.assertFailsWith(proc, "review-low")
        self.assertNotIn("review-high", proc.stdout)

    def test_A3_placeholder_key_value_fails(self):
        for key in ("does", "decision", "done-when", "after-return"):
            for value in ("TBD", "[fill in]"):
                with self.subTest(key=key, value=value):
                    kw = {key.replace("-", "_"): value}
                    text = self.with_state(subagents=live_item("review-high", **kw))
                    self.assertFailsWith(self.run_text(text), "review-high")

    def test_M2_result_sentence_fails(self):
        for sentence in ("running, will land in the transcript", "unknown", "see the log"):
            with self.subTest(result=sentence):
                text = self.with_state(subagents=live_item("review-high", result=sentence))
                self.assertFailsWith(self.run_text(text), "review-high")

    def test_M2_result_relative_path_fails(self):
        text = self.with_state(subagents=live_item("review-high", result="out/result.md"))
        self.assertFailsWith(self.run_text(text), "review-high")

    def test_M2_result_under_tilde_jobs_fails(self):
        text = self.with_state(subagents=live_item("review-high", result="~/.claude/jobs/x/out.md"))
        self.assertFailsWith(self.run_text(text), "review-high")

    def test_M2_result_under_home_jobs_fails(self):
        result = f"{self.home.as_posix()}/.claude/jobs/x/out.md"
        text = self.with_state(runners=live_item("full-tests", result=result))
        self.assertFailsWith(self.run_text(text), "full-tests")

    def test_M2_result_outside_jobs_under_home_passes(self):
        result = f"{self.home.as_posix()}/.claude/handoffs/x/out.md"
        text = self.with_state(runners=live_item("full-tests", result=result))
        self.assertPasses(self.run_text(text))

    def test_M2_result_tilde_path_passes(self):
        text = self.with_state(subagents=live_item("review-high", result="~/notes/result.md"))
        self.assertPasses(self.run_text(text))

    def test_M9_result_windows_absolute_paths_pass(self):
        for result in (
            "C:\\work\\out\\result.md",
            "C:/work/out/result.md",
            "/c/work/out/result.md",
            "/mnt/c/work/out/result.md",
        ):
            with self.subTest(result=result):
                text = self.with_state(subagents=live_item("review-high", result=result))
                self.assertPasses(self.run_text(text))


class DecisionsTest(CheckerCase):
    GOOD = ["Keep the queue unchanged", '"queue migration is out of scope"', "edit src/sync.py only"]

    def with_rows(self, rows):
        return set_section(self.base, "Decisions Made", decisions_table(rows))

    def test_A2_empty_cell_fails_with_row_number(self):
        for col, label in enumerate(("What", "Why", "How")):
            with self.subTest(column=label):
                bad = list(self.GOOD)
                bad[col] = ""
                proc = self.run_text(self.with_rows([self.GOOD, self.GOOD, bad]))
                self.assertFailsWith(proc, "Decisions")
                lines = [ln for ln in proc.stdout.splitlines() if "decisions" in ln.lower()]
                self.assertTrue(
                    any(re.search(r"\b3\b", ln) for ln in lines),
                    f"message lacks the row number 3 (third data row):\n{proc.stdout}",
                )

    def test_A2_placeholder_cell_fails(self):
        for col, label in enumerate(("What", "Why", "How")):
            for value in ("TBD", "[x]", "<x>", "n/a", "..."):
                with self.subTest(column=label, value=value):
                    bad = list(self.GOOD)
                    bad[col] = value
                    proc = self.run_text(self.with_rows([bad]))
                    self.assertFailsWith(proc, "Decisions")

    def test_A2_row_with_only_two_cells_fails(self):
        proc = self.run_text(self.with_rows([["Keep the queue unchanged", '"out of scope"']]))
        self.assertFailsWith(proc, "Decisions")

    def test_A2_zero_rows_fails(self):
        proc = self.run_text(self.with_rows([]))
        self.assertFailsWith(proc, "Decisions")

    def test_A2_header_only_without_separator_fails(self):
        text = set_section(self.base, "Decisions Made", "| What | Why | How |")
        self.assertFailsWith(self.run_text(text), "Decisions")

    def test_M12_how_is_design_document_path_passes(self):
        row = ["Add retry with backoff", '"events drop on timeout"', "docs/retry-design.md"]
        self.assertPasses(self.run_text(self.with_rows([row])))

    def test_M12_how_is_plan_document_path_passes(self):
        row = ["Add retry with backoff", '"events drop on timeout"', "docs/plans/retry-plan.md"]
        self.assertPasses(self.run_text(self.with_rows([row])))

    def test_A2_all_cells_filled_passes(self):
        self.assertPasses(self.run_text(self.with_rows([self.GOOD])))

    NO_DECISIONS = "No major decisions made this session."

    def with_body(self, body):
        return set_section(self.base, "Decisions Made", body)

    def test_A2_no_decisions_sentence_passes(self):
        self.assertPasses(self.run_text(self.with_body(self.NO_DECISIONS)))

    def test_A2_no_decisions_sentence_whitespace_and_period_variants_pass(self):
        for body in (
            f"  {self.NO_DECISIONS}  ",
            self.NO_DECISIONS.rstrip("."),
            self.NO_DECISIONS + ".",
            f"\t{self.NO_DECISIONS.rstrip('.')}   ",
        ):
            with self.subTest(body=body):
                self.assertPasses(self.run_text(self.with_body(body)))

    def test_A2_prose_decision_without_table_fails(self):
        proc = self.run_text(self.with_body("We chose X because Y."))
        self.assertFailsWith(proc, "Decisions")

    def test_A2_sentence_plus_prose_without_table_fails(self):
        proc = self.run_text(self.with_body(self.NO_DECISIONS + "\nWe chose X because Y."))
        self.assertFailsWith(proc, "Decisions")

    def test_A2_sentence_with_good_table_passes(self):
        body = self.NO_DECISIONS + "\n\n" + decisions_table([self.GOOD])
        self.assertPasses(self.run_text(self.with_body(body)))

    def test_A2_sentence_with_empty_cell_table_fails(self):
        bad = list(self.GOOD)
        bad[1] = ""
        body = self.NO_DECISIONS + "\n\n" + decisions_table([bad])
        self.assertFailsWith(self.run_text(self.with_body(body)), "Decisions")


class NextStepTest(CheckerCase):
    def test_M3_placeholder_next_step_fails(self):
        for body in ("---", "[next step]", "TBD", "[다음 단계 작성]", "...", "<next step>"):
            with self.subTest(body=body):
                text = set_section(self.base, "Exact Next Step", body)
                self.assertFailsWith(self.run_text(text), "Exact Next Step")

    def test_M3_all_placeholder_lines_fail(self):
        text = set_section(self.base, "Exact Next Step", "---\n\n[next step]\nTBD")
        self.assertFailsWith(self.run_text(text), "Exact Next Step")

    def test_M3_empty_next_step_fails(self):
        for body in (None, "", "   \n\n"):
            with self.subTest(body=body):
                text = set_section(self.base, "Exact Next Step", body, sep=False)
                self.assertFailsWith(self.run_text(text), "Exact Next Step")

    def test_M3_missing_next_step_section_fails(self):
        lines = self.base.split("\n")
        start = lines.index("## Exact Next Step")
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
        text = "\n".join(lines[:start] + lines[end:])
        self.assertFailsWith(self.run_text(text), "Exact Next Step")

    def test_M3_real_instruction_with_placeholder_line_passes(self):
        text = set_section(self.base, "Exact Next Step", "Open scripts/sync.py and add jitter.\n\n---")
        self.assertPasses(self.run_text(text))


class PlaceholderTest(unittest.TestCase):
    TRUE_CASES = (
        "", "   ", "-", "---", "—", "——", "=", "===", "...", "…",
        "[…]", "[...]", "[next step]", "[branch name]", "<value>", "<path to file>",
        "tbd", "TBD", "Tbd", "todo", "TODO", "fixme", "FIXME", "placeholder", "Placeholder", "n/a", "N/A",
        "  TBD  ",
    )
    FALSE_CASES = (
        "none", "None", "NONE", "main", "/tmp/x", "no", "[x] done", "a <b> c",
        "retry with backoff", "- a bullet", "docs/retry-design.md",
    )

    @classmethod
    def setUpClass(cls):
        cls.mod = load_checker()

    def fn(self):
        if not hasattr(self.mod, "is_placeholder"):
            self.fail("check_handoff.is_placeholder(text) -> bool is missing (spec 5)")
        return self.mod.is_placeholder

    def test_M3_placeholder_values_are_true(self):
        is_placeholder = self.fn()
        for case in self.TRUE_CASES:
            with self.subTest(text=case):
                self.assertIs(is_placeholder(case), True)

    def test_M3_real_values_are_false(self):
        is_placeholder = self.fn()
        for case in self.FALSE_CASES:
            with self.subTest(text=case):
                self.assertIs(is_placeholder(case), False)

    def test_M3_none_is_not_a_placeholder(self):
        is_placeholder = self.fn()
        self.assertIs(is_placeholder("none"), False)


class AbsolutePathTest(unittest.TestCase):
    TRUE_CASES = (
        "/home/u/x", "/tmp/out/result.md", "~/x", "~/notes/result.md",
        "C:\\x", "C:/x", "c:\\x", "D:\\work\\out.md", "C:\\work\\out\\result.md",
        "/c/x", "/c/work/out/result.md", "/mnt/c/x", "/mnt/c/work/out/result.md",
    )
    FALSE_CASES = (
        "", "running", "unknown", "result.md", "out/result.md", "./out.md", "../out.md",
        "see /tmp/x for details", "C:", "none",
    )

    @classmethod
    def setUpClass(cls):
        cls.mod = load_checker()

    def fn(self):
        if not hasattr(self.mod, "is_absolute_path"):
            self.fail("check_handoff.is_absolute_path(text) -> bool is missing (spec 10; assumed name)")
        return self.mod.is_absolute_path

    def test_M9_absolute_paths_are_accepted(self):
        is_absolute_path = self.fn()
        for case in self.TRUE_CASES:
            with self.subTest(path=case):
                self.assertIs(is_absolute_path(case), True)

    def test_M2_non_paths_are_rejected(self):
        is_absolute_path = self.fn()
        for case in self.FALSE_CASES:
            with self.subTest(path=case):
                self.assertIs(is_absolute_path(case), False)



# --- 13.1: Toplevel head line ----------------------------------------------------------
class ToplevelTest(CheckerCase):
    LINE = "**Toplevel:** /home/u/sample-project\n"

    def test_H5_missing_toplevel_fails(self):
        self.assertFailsWith(self.run_text(self.base.replace(self.LINE, "")), "Toplevel")

    def test_H5_relative_or_placeholder_toplevel_fails(self):
        for value in ("sample-project", "[project key]", "", "see the repo"):
            with self.subTest(value=value):
                text = self.base.replace(self.LINE, f"**Toplevel:** {value}\n")
                self.assertFailsWith(self.run_text(text), "Toplevel")

    def test_H5_windows_toplevel_passes(self):
        for value in ("C:/work/sample", "C:\\work\\sample", "/c/work/sample"):
            with self.subTest(value=value):
                self.assertPasses(self.run_text(self.base.replace(self.LINE, f"**Toplevel:** {value}\n")))


# --- 13.2: Live scheduled, ids in names, nested bullets ------------------------------------
class LiveSchemaTest(CheckerCase):
    def test_H4_missing_live_scheduled_fails(self):
        self.assertFailsWith(self.run_text(self.with_state(scheduled=False)), "Live scheduled")

    def test_H4_empty_live_scheduled_fails(self):
        self.assertFailsWith(self.run_text(self.with_state(scheduled="")), "Live scheduled")

    def test_H4_scheduled_item_with_six_keys_passes(self):
        self.assertPasses(self.run_text(self.with_state(scheduled=scheduled_item())))

    def test_H4_scheduled_item_missing_key_fails(self):
        for key in SCHEDULED_KEYS:
            with self.subTest(key=key):
                text = self.with_state(scheduled=scheduled_item(omit=(key,)))
                self.assertFailsWith(self.run_text(text), "nightly-check" if key != "name" else "name")

    def test_H4_scheduled_placeholder_fires_at_fails(self):
        text = self.with_state(scheduled=scheduled_item(fires_at="[time or trigger]"))
        self.assertFailsWith(self.run_text(text), "nightly-check", "fires-at")

    def test_H4_name_without_id_fails_for_subagents_and_runners(self):
        for field in ("subagents", "runners"):
            with self.subTest(field=field):
                text = self.with_state(**{field: live_item("review-high", item_id=None)})
                self.assertFailsWith(self.run_text(text), "review-high", "id")

    def test_H4_name_with_pid_or_shell_id_passes(self):
        for item_id in ("12345", "bash_3", "task-7f2a"):
            with self.subTest(item_id=item_id):
                self.assertPasses(self.run_text(self.with_state(runners=live_item("full-tests", item_id=item_id))))

    def test_M6_transcript_result_path_passes(self):
        result = "/home/u/.claude/projects/p/s/subagents/agent-a1b2c3d4.jsonl"
        self.assertPasses(self.run_text(self.with_state(subagents=live_item(result=result))))

    def test_L4_nested_bullets_under_a_key_are_not_items(self):
        item = live_item("review-high") + "\n      - copy the result file\n      - then report it"
        self.assertPasses(self.run_text(self.with_state(subagents=item)))

    def test_L4_optional_and_unknown_keys_keep_the_item_whole(self):
        item = live_item("review-high") + ("\n    started: 10:05\n    expected-by: 11:00"
                                           "\n    durable-copy: /home/u/copies/out.md")
        self.assertPasses(self.run_text(self.with_state(subagents=item)))

    def test_L4_unknown_key_after_result_does_not_change_result(self):
        item = live_item("review-high", omit=("done-when", "after-return")) + (
            "\n    durable-copy: /home/u/.claude/jobs/x/out.md"
            "\n    done-when: result.md exists\n    after-return: report it")
        self.assertPasses(self.run_text(self.with_state(subagents=item)))


# --- 13.3: checker options and robustness -----------------------------------------------
class GitArgumentTest(CheckerCase):
    def without_state(self):
        lines = self.base.split("\n")
        start = lines.index("## Session State")
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
        return "\n".join(lines[:start] + lines[end:])

    def test_M2_git_yes_without_session_state_fails(self):
        self.assertFailsWith(self.run_text(self.without_state(), args=("--git", "yes")), "Session State")

    def test_HC_git_no_without_session_state_fails(self):
        self.assertFailsWith(self.run_text(self.without_state(), args=("--git", "no")), "Session State")

    def test_M2_no_git_argument_without_session_state_passes(self):
        self.assertPasses(self.run_text(self.without_state()))

    def test_M2_git_yes_with_session_state_passes(self):
        self.assertPasses(self.run_text(self.base, args=("--git", "yes")))

    def test_M2_bad_git_value_is_usage_error(self):
        self.assertEqual(self.run_text(self.base, args=("--git", "maybe")).returncode, 2)


class TemplateNextStepTest(CheckerCase):
    def template_next_step(self):
        lines = TEMPLATE.read_text(encoding="utf-8").split("\n")
        start = lines.index("## Exact Next Step")
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
        return "\n".join(lines[start + 1:end]).strip("\n")

    def test_M1_multiline_bracket_next_step_from_template_fails(self):
        body = self.template_next_step()
        self.assertGreater(len(body.split("\n")), 2, body)
        text = set_section(self.base, "Exact Next Step", body, sep=False)
        self.assertFailsWith(self.run_text(text), "Exact Next Step")

    def test_M1_unfilled_template_fails_on_exact_next_step(self):
        self.assertFailsWith(self.run_text(TEMPLATE.read_text(encoding="utf-8")), "Exact Next Step")

    def test_M1_real_step_with_bracketed_link_passes(self):
        text = set_section(self.base, "Exact Next Step", "[Open the design](docs/retry-design.md) and add jitter.")
        self.assertPasses(self.run_text(text))


class CrashTest(CheckerCase):
    def test_M5_unexpected_exception_exits_2_with_traceback_tail(self):
        path = self.tmp / "h.md"
        path.write_text(self.base, encoding="utf-8", newline="\n")
        code = (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('c', {str(CHECKER)!r})\n"
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
            "def boom(lines): raise RuntimeError('checker bug here')\n"
            "mod.decisions_failures = boom\n"
            f"sys.exit(mod.run([{str(path)!r}]))\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              encoding="utf-8", env=self.env())
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        tail = proc.stderr.strip().splitlines()
        self.assertLessEqual(len(tail), 5, proc.stderr)
        self.assertIn("RuntimeError: checker bug here", tail[-1])
        self.assertNotIn("[PASS]", proc.stdout)


class NoDecisionsWordTest(CheckerCase):
    def test_L3_none_word_passes(self):
        for body in ("None", "None.", "none", "NONE."):
            with self.subTest(body=body):
                self.assertPasses(self.run_text(set_section(self.base, "Decisions Made", body)))

    def test_L3_none_with_more_prose_fails(self):
        self.assertFailsWith(self.run_text(set_section(self.base, "Decisions Made", "None.\nWe chose X.")),
                             "Decisions")


class PathNormalizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_checker()

    def test_L8_jobs_paths_in_windows_forms_are_detected(self):
        for path in (
            "C:\\Work\\Dev\\.claude\\jobs\\x\\out.md",
            "c:/work/Dev/.claude/jobs/x/out.md",
            "C:/Work/Dev/.CLAUDE/Jobs/x/out.md",
            "/c/Work/Dev/.claude/jobs/x/out.md",
            "/mnt/c/Work/Dev/.claude/jobs/x/out.md",
            "~/.claude/jobs/x/out.md",
            "/srv/u/.claude/jobs/x/out.md",
        ):
            with self.subTest(path=path):
                self.assertIs(self.mod.is_under_jobs(path), True)

    def test_L8_non_jobs_paths_are_not_detected(self):
        for path in ("/home/u/.claude/jobsite/x", "/home/u/.Claude/jobs/x", "/home/u/.claude/handoffs/x"):
            with self.subTest(path=path):
                self.assertIs(self.mod.is_under_jobs(path), False)

    def test_H5_path_key_equal_forms(self):
        key = self.mod.path_key
        self.assertEqual(key("C:\\Work\\Dev\\proj\\"), key("c:/work/dev/proj"))
        self.assertEqual(key("/c/Work/Dev/proj"), key("C:/Work/Dev/proj"))
        self.assertEqual(key("/mnt/c/Work/Dev/proj/"), key("C:\\Work\\Dev\\proj"))
        self.assertEqual(key("/home/u/proj/"), "/home/u/proj")
        self.assertNotEqual(key("/home/A/proj"), key("/home/a/proj"))


# --- 14.1: Goal (carried) --------------------------------------------------------------------
class GoalCarriedTest(CheckerCase):
    def with_goal(self, **kw):
        return set_section(self.base, "Goal (carried)", goal_section(**kw))

    def test_C1_missing_goal_section_fails(self):
        self.assertFailsWith(self.run_text(without_section(self.base, "Goal (carried)")), "Goal (carried)")

    def test_C1_missing_key_fails_with_its_name(self):
        for key in ("Origin", "Goal", "Done-when", "Constraints", "Changes"):
            with self.subTest(key=key):
                self.assertFailsWith(self.run_text(self.with_goal(omit=(key,))), "Goal (carried)", key)

    def test_C1_placeholder_value_fails_with_key_name(self):
        for key, kw in (("Origin", "origin"), ("Goal", "goal"), ("Done-when", "done"),
                        ("Constraints", "constraints"), ("Changes", "changes")):
            for value in ("", "TBD", "[fill in]", "<x>"):
                with self.subTest(key=key, value=value):
                    self.assertFailsWith(self.run_text(self.with_goal(**{kw: value})), "Goal (carried)", key)

    def test_C1_changes_none_and_filled_entry_pass(self):
        self.assertPasses(self.run_text(self.with_goal(changes="none")))
        self.assertPasses(self.run_text(self.with_goal(changes=CHANGE_1)))

    def test_C1_empty_goal_section_fails(self):
        self.assertFailsWith(self.run_text(set_section(self.base, "Goal (carried)", None)), "Goal (carried)")


class GoalChainTest(CheckerCase):
    """`**Continues:**` points at a previous file; its Goal (carried) is the baseline."""

    def setUp(self):
        super().setUp()
        self.prev_text = PREVIOUS.read_text(encoding="utf-8")
        self.prev = self.tmp / "previous.md"

    def chain(self, goal_kw=None, prev_kw=None, prev_text=None):
        """Write the previous file (optionally with another Goal (carried)) and check a current file pointing at it."""
        text = prev_text if prev_text is not None else self.prev_text
        if prev_kw is not None:
            text = set_section(text, "Goal (carried)", goal_section(**prev_kw))
        self.prev.write_text(text, encoding="utf-8", newline="\n")
        cur = self.base.replace("**Continues:** none", f"**Continues:** {self.prev}")
        if goal_kw is not None:
            cur = set_section(cur, "Goal (carried)", goal_section(**goal_kw))
        return self.run_text(cur)

    def test_C1_identical_goal_passes(self):
        self.assertPasses(self.chain())

    def test_C1_changed_field_without_changes_entry_fails(self):
        for kw in (dict(goal="A different goal. User: \"new\""), dict(done="something else"),
                   dict(origin="/home/u/first.md · 2026-11-01")):
            with self.subTest(changed=list(kw)):
                proc = self.chain(goal_kw=kw)
                self.assertFailsWith(proc, "Goal (carried) changed without a Changes entry")

    def test_C1_new_changes_entry_with_quote_passes_even_when_goal_changed(self):
        kw = dict(goal="Sync job and queue. User: \"also cover the queue\"", changes=CHANGE_1)
        self.assertPasses(self.chain(goal_kw=kw))

    def test_C1_new_changes_entry_with_corner_quotes_passes(self):
        kw = dict(changes='2026-11-09 「큐도 포함해」 : sync job only → sync job and queue')
        self.assertPasses(self.chain(goal_kw=kw))

    def test_C1_new_changes_entry_without_quote_fails(self):
        kw = dict(changes="2026-11-09 : sync job only → sync job and queue")
        self.assertFailsWith(self.chain(goal_kw=kw), "Goal (carried)", "Changes")

    def test_C1_second_entry_appended_after_first_passes(self):
        prev = dict(changes=CHANGE_1)
        cur = dict(goal="Sync job only again. User: \"drop the queue again\"", changes=f"{CHANGE_1} | {CHANGE_2}")
        self.assertPasses(self.chain(goal_kw=cur, prev_kw=prev))

    def test_C1_same_entry_count_with_changes_text_requires_identical_goal(self):
        prev = dict(changes=CHANGE_1)
        self.assertPasses(self.chain(goal_kw=prev, prev_kw=prev))
        proc = self.chain(goal_kw=dict(goal="drifted", changes=CHANGE_1), prev_kw=prev)
        self.assertFailsWith(proc, "Goal (carried) changed without a Changes entry")

    def test_C1_changes_entries_removed_fails(self):
        # a new file need not carry the earlier Changes entries, as long as they are in the history file
        prev = dict(changes=f"{CHANGE_1} | {CHANGE_2}")
        with self.subTest("the left-out entry is nowhere"):
            self.assertFailsWith(self.chain(goal_kw=dict(changes=CHANGE_1), prev_kw=prev), "Changes " + KEPT)
        with self.subTest("the left-out entry is in the history file"):
            store_history(self.home, [history_row("change", CHANGE_2)])
            self.assertPasses(self.chain(goal_kw=dict(changes=CHANGE_1), prev_kw=prev))

    def test_C1_previous_without_goal_section_skips_comparison(self):
        prev_text = without_section(self.prev_text, "Goal (carried)")
        self.assertPasses(self.chain(goal_kw=dict(goal="anything new"), prev_text=prev_text))

    def test_C1_continues_none_does_not_compare(self):
        self.assertPasses(self.run_text(set_section(self.base, "Goal (carried)", goal_section(goal="fresh"))))


# --- 14.2: Continues head line ---------------------------------------------------------------
class ContinuesTest(CheckerCase):
    LINE = "**Continues:** none\n"

    def test_C2_missing_continues_fails(self):
        self.assertFailsWith(self.run_text(self.base.replace(self.LINE, "")), "Continues")

    def test_C2_none_passes(self):
        self.assertPasses(self.run_text(self.base))

    def test_C2_existing_absolute_path_passes(self):
        prev = self.tmp / "prev.md"
        prev.write_text(PREVIOUS.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        self.assertPasses(self.run_text(self.base.replace(self.LINE, f"**Continues:** {prev}\n")))

    def test_C2_missing_file_fails(self):
        gone = self.tmp / "no-such-handoff.md"
        proc = self.run_text(self.base.replace(self.LINE, f"**Continues:** {gone}\n"))
        self.assertFailsWith(proc, "Continues")
        self.assertIn("no-such-handoff.md", proc.stdout)

    def test_C2_relative_or_placeholder_value_fails(self):
        for value in ("prev.md", "[previous handoff path]", "", "the last one"):
            with self.subTest(value=value):
                proc = self.run_text(self.base.replace(self.LINE, f"**Continues:** {value}\n"))
                self.assertFailsWith(proc, "Continues")


# --- 14.3: Closed (pointers) -----------------------------------------------------------------
class ClosedPointersTest(CheckerCase):
    def history(self, keys=("key-a", "key-b")):
        path = self.tmp / "history.md"
        lines = [f"2026-11-08 · {k} · finished the {k} step · /tmp/evidence/{k}.md" for k in keys]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return path

    def with_closed(self, line):
        text = self.base.replace("## What We Are Building\n", f"## Closed (pointers)\n\n{line}\n\n---\n\n## What We Are Building\n", 1)
        self.assertIn("## Closed (pointers)", text)
        return text

    def test_C3_no_closed_section_passes(self):
        self.assertNotIn("Closed (pointers)", self.base)
        self.assertPasses(self.run_text(self.base))

    def test_C3_valid_pointer_passes(self):
        path = self.history()
        text = self.with_closed(f"- 2 items closed → {path} (keys: key-a, key-b)")
        self.assertPasses(self.run_text(text))

    def test_C3_listed_key_missing_from_history_fails(self):
        path = self.history(keys=("key-a",))
        text = self.with_closed(f"- 2 items closed → {path} (keys: key-a, key-b)")
        proc = self.run_text(text)
        self.assertFailsWith(proc, "Closed (pointers)", "key-b")

    def test_C3_history_path_missing_fails(self):
        gone = self.tmp / "no-history.md"
        text = self.with_closed(f"- 1 items closed → {gone} (keys: key-a)")
        self.assertFailsWith(self.run_text(text), "Closed (pointers)", "no-history.md")

    def test_C3_relative_history_path_fails(self):
        self.history()
        text = self.with_closed("- 1 items closed → history.md (keys: key-a)")
        self.assertFailsWith(self.run_text(text), "Closed (pointers)")

    def test_C3_section_without_pointer_line_fails(self):
        self.assertFailsWith(self.run_text(self.with_closed("nothing closed")), "Closed (pointers)")

    def test_C3_pointer_without_keys_fails(self):
        path = self.history()
        self.assertFailsWith(self.run_text(self.with_closed(f"- 0 items closed → {path} (keys: )")),
                             "Closed (pointers)")


# --- 14.5: length budget -----------------------------------------------------------------------
def pad_lines(count):
    """`count` bytes of `x x x` lines, each ending in a newline and at most 1000 characters long: padding that reaches a
    size without one line over the long-line WARNING's 2000 characters (leanfix), which a single padding line now draws.
    The spaces keep the lines from reading as a private key body."""
    out = []
    while count > 0:
        take = min(count, 1001)
        out.append(("x " * take)[:take - 1] + "\n")
        count -= take
    return "".join(out)


class SizeWarningTest(CheckerCase):
    LIMIT = 24 * 1024
    WARNING = re.compile(r"^WARNING: handoff file is (\d+) KiB \(over 24 KiB\)$", re.M)

    def sized(self, size, base=None):
        """The valid fixture (or `base`) padded (in the last section) to exactly `size` bytes."""
        text = (base or self.base).rstrip("\n") + "\n"
        pad = size - len(text.encode("utf-8"))
        self.assertGreater(pad, 0)
        return text + pad_lines(pad)

    def test_C5_over_24_kib_warns_once_and_keeps_exit_0(self):
        text = self.sized(self.LIMIT + 1)
        self.assertEqual(len(text.encode("utf-8")), self.LIMIT + 1)
        proc = self.run_text(text)
        self.assertPasses(proc)
        found = self.WARNING.findall(proc.stdout)
        self.assertEqual(len(found), 1, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)

    def test_C5_warning_number_is_the_size_in_kib(self):
        proc = self.run_text(self.sized(40 * 1024))
        self.assertEqual(self.WARNING.findall(proc.stdout), ["40"], proc.stdout)

    def test_C5_exactly_24_kib_does_not_warn(self):
        text = self.sized(self.LIMIT)
        self.assertEqual(len(text.encode("utf-8")), self.LIMIT)
        proc = self.run_text(text)
        self.assertPasses(proc)
        self.assertNotIn("WARNING", proc.stdout)

    def test_C5_small_valid_fixture_does_not_warn(self):
        self.assertNotIn("WARNING", self.run_text(self.base).stdout)

    def test_F2_warning_comes_after_the_result_block(self):
        for base, mark, steps in ((self.base, "[PASS]", [STEP_SIZE]),
                                  (self.base.replace("**Continues:** none\n", ""), "[FAIL]", [STEP_SIZE, STEP_FAILS])):
            with self.subTest(result=mark):
                out = self.run_text(self.sized(self.LIMIT + 10, base)).stdout.splitlines()
                self.assertTrue(out[0].startswith(mark), out)
                self.assertEqual(out[-len(steps):], steps, out)
                self.assertTrue(self.WARNING.match(out[-len(steps) - 1]), out)
                self.assertEqual(len([ln for ln in out if ln.startswith("WARNING")]), 1, out)

    def test_C5_warning_does_not_hide_a_failure(self):
        text = self.sized(self.LIMIT + 10, self.base.replace("**Continues:** none\n", ""))
        proc = self.run_text(text)
        self.assertFailsWith(proc, "Continues")
        self.assertEqual(len(self.WARNING.findall(proc.stdout)), 1, proc.stdout)


class CheckerRunLogTest(CheckerCase):
    def test_A12_check_run_appends_record(self):
        proc = self.run_text(self.base, args=("--git", "yes"))
        recs = [json.loads(ln) for ln in (self.tmp / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        self.assertEqual((rec["script"], rec["mode"], rec["exit"]), ("check_handoff.py", "check", 0))
        self.assertEqual(rec["handoff"], str(self.tmp / "handoff.md"))
        self.assertEqual(rec["args"], [str(self.tmp / "handoff.md"), "--git", "yes"])
        self.assertEqual(rec["stdout"], proc.stdout.splitlines())
        self.assertIsNone(rec["continue"])
        self.assertIsNone(rec["checker"])

    def test_A12_unwritable_log_keeps_result(self):
        blocker = self.tmp / "blocker"
        blocker.write_text("file", encoding="utf-8")
        proc = self.run_text(self.base, extra_env={"HANDOFF_LOG": str(blocker / "x.jsonl")})
        self.assertPasses(proc)
        self.assertIn("WARNING: run log not written:", proc.stderr)


# --- 16.3: Session State and Live fields outside git ---------------------------------------------
class GitOutsideTest(CheckerCase):
    NA = dict(branch="n/a", head="n/a", uncommitted="n/a", unpushed="n/a", lockfile="n/a")

    def test_HC_git_no_with_na_git_fields_and_live_fields_passes(self):
        self.assertPasses(self.run_text(self.with_state(**self.NA), args=("--git", "no")))

    def test_HC_git_no_with_live_items_passes(self):
        text = self.with_state(subagents=live_item(), runners=live_item("full-tests", item_id="b7f3e2"), **self.NA)
        self.assertPasses(self.run_text(text, args=("--git", "no")))

    def test_HC_git_no_without_git_fields_passes_when_live_fields_exist(self):
        lines = [ln for ln in state_section().split("\n") if not ln.startswith(tuple(f"- **{f}:**" for f in STATE_FIELDS))]
        text = set_section(self.base, "Session State", "\n".join(lines))
        self.assertPasses(self.run_text(text, args=("--git", "no")))

    def test_HC_git_no_still_requires_each_live_field(self):
        for label, kw in (("Live subagents", "subagents"), ("Live runners", "runners"), ("Live scheduled", "scheduled")):
            with self.subTest(field=label):
                proc = self.run_text(self.with_state(**{kw: False}, **self.NA), args=("--git", "no"))
                self.assertFailsWith(proc, label)

    def test_HC_git_no_still_checks_live_items(self):
        text = self.with_state(subagents=live_item("review-high", omit=("result",)), **self.NA)
        self.assertFailsWith(self.run_text(text, args=("--git", "no")), "review-high", "result")

    def test_HC_git_no_rejects_other_placeholders_in_git_fields(self):
        proc = self.run_text(self.with_state(branch="[branch name]", head="n/a"), args=("--git", "no"))
        self.assertFailsWith(proc, "Branch")

    def test_HC_na_git_fields_fail_inside_git_and_without_the_argument(self):
        for args in (("--git", "yes"), ()):
            with self.subTest(args=args):
                self.assertFailsWith(self.run_text(self.with_state(**self.NA), args=args), "Branch")


# --- 16.4: Goal (carried) and Live items along the chain -------------------------------------------
class ChainStrictTest(CheckerCase):
    chain = GoalChainTest.chain

    def setUp(self):
        super().setUp()
        self.prev_text = PREVIOUS.read_text(encoding="utf-8")
        self.prev = self.tmp / "previous.md"

    def test_L5_origin_must_start_with_an_absolute_path(self):
        for origin in ("this file · 2026-11-08", "somewhere · 2026-11-08", "first handoff"):
            with self.subTest(origin=origin):
                proc = self.run_text(set_section(self.base, "Goal (carried)", goal_section(origin=origin)))
                self.assertFailsWith(proc, "Goal (carried)", "Origin")

    def test_M1_origin_change_fails_even_with_a_new_changes_entry(self):
        kw = dict(origin="/elsewhere/other.md · 2026-11-09", changes=CHANGE_1)
        self.assertFailsWith(self.chain(goal_kw=kw), "Goal (carried)", "Origin")

    def test_M1_rewritten_previous_changes_entry_fails_at_equal_count(self):
        prev = dict(changes=CHANGE_1)
        cur = dict(changes='2026-11-09 "something else entirely" : a → b')
        with self.subTest("the earlier entry is nowhere"):
            self.assertFailsWith(self.chain(goal_kw=cur, prev_kw=prev), "Changes " + KEPT)
        with self.subTest("the earlier entry is in the history file"):  # a new entry with a quote; the old one is stored
            store_history(self.home, [history_row("change", CHANGE_1)])
            self.assertPasses(self.chain(goal_kw=cur, prev_kw=prev))

    def test_M1_rewritten_previous_changes_entry_fails_when_one_is_added(self):
        prev = dict(changes=CHANGE_1)
        cur = dict(changes=f'2026-11-09 "rewritten" : a → b | {CHANGE_2}')
        with self.subTest("the earlier entry is nowhere"):
            self.assertFailsWith(self.chain(goal_kw=cur, prev_kw=prev), "Changes " + KEPT)
        with self.subTest("the earlier entry is in the history file"):  # two new entries, each with a quote
            store_history(self.home, [history_row("change", CHANGE_1)])
            self.assertPasses(self.chain(goal_kw=cur, prev_kw=prev))

    def test_M1_continues_pointing_at_this_file_fails(self):
        path = self.tmp / "handoff.md"
        proc = self.run_text(self.base.replace("**Continues:** none", f"**Continues:** {path}"))
        self.assertFailsWith(proc, "Continues")
        self.assertIn("itself", proc.stdout)

    def test_M1_continues_with_another_toplevel_fails(self):
        self.prev.write_text(self.prev_text.replace("**Toplevel:** /home/u/sample-project", "**Toplevel:** /home/u/other"),
                             encoding="utf-8", newline="\n")
        proc = self.run_text(self.base.replace("**Continues:** none", f"**Continues:** {self.prev}"))
        self.assertFailsWith(proc, "Toplevel")

    def test_M1_continues_previous_without_toplevel_skips_that_comparison(self):
        self.prev.write_text(self.prev_text.replace("**Toplevel:** /home/u/sample-project\n", ""),
                             encoding="utf-8", newline="\n")
        self.assertPasses(self.run_text(self.base.replace("**Continues:** none", f"**Continues:** {self.prev}")))

    def current_with(self, **state_kw):
        cur = self.base.replace("**Continues:** none", f"**Continues:** {self.prev}")
        return set_section(cur, "Session State", state_section(**state_kw))

    def test_M2_previous_live_item_missing_fails(self):
        self.prev.write_text(self.prev_text, encoding="utf-8", newline="\n")
        proc = self.run_text(self.current_with(subagents=live_item(), runners=None))
        self.assertFailsWith(proc, "Live item full-tests (b7f3e2) from the previous handoff is missing")
        self.assertNotIn("review-high (a1b2c3d4) from the previous", proc.stdout)

    def test_M2_previous_live_item_carried_to_another_field_passes(self):
        self.prev.write_text(self.prev_text, encoding="utf-8", newline="\n")
        runners = live_item("full-tests", item_id="b7f3e2") + "\n" + live_item("review-high", item_id="a1b2c3d4")
        self.assertPasses(self.run_text(self.current_with(subagents=None, runners=runners)))

    def test_M2_previous_live_item_closed_by_its_id_passes(self):
        self.prev.write_text(self.prev_text, encoding="utf-8", newline="\n")
        history = self.tmp / "history.md"
        history.write_text("2026-11-08 · b7f3e2 · full tests finished · /home/u/logs/full-tests.log\n",
                           encoding="utf-8", newline="\n")
        text = self.current_with(subagents=live_item(), runners=None).replace(
            "## What We Are Building\n", f"## Closed (pointers)\n\n- 1 items closed → {history} (keys: b7f3e2)\n\n---\n\n## What We Are Building\n", 1)
        self.assertPasses(self.run_text(text))

    def test_M2_previous_scheduled_item_without_id_is_matched_by_name(self):
        prev = set_section(self.prev_text, "Session State", state_section(
            subagents=live_item(), runners=live_item("full-tests", item_id="b7f3e2"), scheduled=scheduled_item()))
        self.prev.write_text(prev, encoding="utf-8", newline="\n")
        cur_kw = dict(subagents=live_item(), runners=live_item("full-tests", item_id="b7f3e2"))
        self.assertFailsWith(self.run_text(self.current_with(**cur_kw)), "nightly-check")
        self.assertPasses(self.run_text(self.current_with(scheduled=scheduled_item(), **cur_kw)))


# --- 16.7: volatile result locations ----------------------------------------------------------------
class VolatileResultTest(CheckerCase):
    def test_M7_result_under_claude_tmp_tasks_fails(self):
        for result in ("/tmp/claude-501/p/s/tasks/b1x2.output", "/private/tmp/claude-501/p/s/tasks/b1x2.output",
                       "/tmp/./claude-501/p/s/tasks/b1x2.output", "//tmp/claude-501/p/tasks/x.output"):
            with self.subTest(result=result):
                text = self.with_state(runners=live_item("full-tests", item_id="b7f3e2", result=result))
                self.assertFailsWith(self.run_text(text), "full-tests", "volatile")

    def test_M7_other_tmp_paths_pass(self):
        for result in ("/tmp/handoff-fixture/result.md", "/tmp/claudette/out.md"):
            with self.subTest(result=result):
                text = self.with_state(runners=live_item("full-tests", item_id="b7f3e2", result=result))
                self.assertPasses(self.run_text(text))

    def test_L7_jobs_with_dot_or_double_slash_is_detected(self):
        mod = load_checker()
        for path in ("/home/u/.claude/./jobs/x/out.md", "/home/u/.claude//jobs/x/out.md",
                     "/home/u//.claude/jobs/x/out.md", "C:\\u\\.claude\\.\\jobs\\x"):
            with self.subTest(path=path):
                self.assertIs(mod.is_under_jobs(path), True)
        text = self.with_state(runners=live_item("full-tests", item_id="b7f3e2", result="/home/u/.claude/./jobs/x/out.md"))
        self.assertFailsWith(self.run_text(text), "full-tests", "jobs")


# --- 16.8: next-step block, ids, Closed keys -----------------------------------------------------------
class NextStepAngleBlockTest(CheckerCase):
    def test_L4_multiline_angle_block_next_step_fails(self):
        body = "<The single most important thing to do on resuming,\nprecise enough that no thinking is needed.>"
        self.assertFailsWith(self.run_text(set_section(self.base, "Exact Next Step", body, sep=False)), "Exact Next Step")

    def test_L4_real_step_with_inline_angle_text_passes(self):
        body = "Run `python -m unittest` and read <the first failure> in the output."
        self.assertPasses(self.run_text(set_section(self.base, "Exact Next Step", body, sep=False)))


class NameIdTest(CheckerCase):
    def test_L8_status_words_and_bad_characters_are_not_ids(self):
        for item_id in ("running", "DONE", "pending", "none", "TBD", "todo", "has space", "a/b", "x*"):
            for field in ("subagents", "runners"):
                with self.subTest(item_id=item_id, field=field):
                    text = self.with_state(**{field: live_item("review-high", item_id=item_id)})
                    self.assertFailsWith(self.run_text(text), "review-high", "id")

    def test_L8_id_characters_allowed(self):
        for item_id in ("a1b2c3d4", "bash_3", "task-7f2a", "shell.1", "pid:4242", "afix3-opus-high-875dec72"):
            with self.subTest(item_id=item_id):
                self.assertPasses(self.run_text(self.with_state(subagents=live_item("review-high", item_id=item_id))))


class ClosedKeyExactTest(CheckerCase):
    history, with_closed = ClosedPointersTest.history, ClosedPointersTest.with_closed

    def test_L9_key_must_match_a_whole_history_key(self):
        path = self.history(keys=("key-a",))
        proc = self.run_text(self.with_closed(f"- 1 items closed → {path} (keys: a)"))
        self.assertFailsWith(proc, "Closed (pointers)", "a")

    def test_L9_whole_key_passes(self):
        path = self.history(keys=("a", "key-b"))
        self.assertPasses(self.run_text(self.with_closed(f"- 2 items closed → {path} (keys: a, key-b)")))


# --- 17.2: secret-like values ---------------------------------------------------------------------
# Tokens are assembled at run time: no file of this public repository holds a complete token.
SECRETS = (
    ("GitHub token", "gh" + "p_" + "a" * 36),
    ("GitHub token", "gh" + "s_" + "B1" * 18),
    ("GitHub fine-grained token", "github" + "_pat_" + "C" * 22),
    ("sk- API key", "sk" + "-" + "dE4" * 7),
    ("Slack token", "xo" + "xb-" + "1" * 10),
    ("AWS access key", "AK" + "IA" + "Q" * 16),
    ("Google API key", "AI" + "za" + "e" * 35),
)
TOKEN = SECRETS[0][1]


class SecretTest(CheckerCase):
    def with_note(self, line):
        """The valid fixture with `line` as the body of Environment & Setup Notes, and that line's number."""
        text = set_section(self.base, "Environment & Setup Notes", line, sep=False)
        return text, text.split("\n").index(line) + 1

    def test_F1_each_kind_fails_with_kind_and_line_but_no_value(self):
        for kind, token in SECRETS:
            with self.subTest(kind=kind):
                text, n = self.with_note(f"Set the variable to {token} before the run.")
                proc = self.run_text(text)
                self.assertFailsWith(proc, f"secret-like value ({kind}) on line {n}; replace it with REDACTED")
                self.assertNotIn(token, proc.stdout + proc.stderr)
                self.assertNotIn(token, (self.tmp / "runs.jsonl").read_text(encoding="utf-8"))

    def test_F1_value_echoed_by_another_failure_is_not_printed(self):
        text = self.base.replace("**Toplevel:** /home/u/sample-project", f"**Toplevel:** {TOKEN}")
        proc = self.run_text(text)
        self.assertFailsWith(proc, "Toplevel", "secret-like value (GitHub token) on line 6")
        self.assertNotIn(TOKEN, proc.stdout + proc.stderr)

    def test_F1_value_cut_by_a_truncated_message_is_not_printed(self):
        item = "- " + "x" * 95 + " " + TOKEN + " with no labels at all"
        text = set_section(self.base, "What Has NOT Been Tried Yet", item)
        proc = self.run_text(text)
        self.assertFailsWith(proc, "what/why/how", "secret-like value (GitHub token)")
        self.assertNotIn(TOKEN[:12], proc.stdout + proc.stderr)

    def test_F1_value_in_the_previous_file_is_not_printed(self):
        prev = self.tmp / "previous.md"
        prev_text = PREVIOUS.read_text(encoding="utf-8").replace("/home/u/sample-project", f"/home/u/{TOKEN}")
        prev.write_text(prev_text, encoding="utf-8", newline="\n")
        proc = self.run_text(self.base.replace("**Continues:** none", f"**Continues:** {prev}"))
        self.assertFailsWith(proc, "another **Toplevel:**")
        self.assertNotIn(TOKEN[:12], proc.stdout + proc.stderr)

    def test_F1_line_with_EXAMPLE_is_skipped(self):
        for line in (f"The docs show {'AK' + 'IA' + 'IOSFODNN7' + 'EXAMPLE'} as a key.",
                     f"EXAMPLE only: {TOKEN}"):
            with self.subTest(line=line[:20]):
                self.assertPasses(self.run_text(self.with_note(line)[0]))

    def test_F1_prose_about_tokens_passes(self):
        line = "Send the bearer token in the header; the password stays in the vault; sk-short; ghp_ is a prefix."
        self.assertPasses(self.run_text(self.with_note(line)[0]))

    def test_F1_kebab_word_ending_in_sk_is_not_a_key(self):
        slugs = ("task", "retry", "the", "sync", "job", "with", "backoff"), ("disk", "usage", "report", "for", "the", "hosts")
        line = "See " + " and ".join("-".join(s) for s in slugs) + "."  # assembled: a plain sk- grep would flag it
        self.assertPasses(self.run_text(self.with_note(line)[0]))

    def test_F1_redacted_marker_passes(self):
        self.assertPasses(self.run_text(self.with_note("Set the variable to REDACTED before the run.")[0]))

    def test_F1_each_kind_in_a_printed_item_is_not_printed(self):
        # The item lacks what/why/how, so its excerpt is printed: only redaction keeps the value out.
        for kind, token in SECRETS:
            with self.subTest(kind=kind):
                text = set_section(self.base, "What Has NOT Been Tried Yet", f"- Try {token} on the mirror before the release run")
                proc = self.run_text(text)
                self.assertFailsWith(proc, "what/why/how", f"secret-like value ({kind})")
                self.assertIn("REDACTED on the mirror", proc.stdout)
                self.assertNotIn(token, proc.stdout + proc.stderr)
                self.assertNotIn(token, (self.tmp / "runs.jsonl").read_text(encoding="utf-8"))

    def test_M1_sk_kebab_names_in_paths_and_branches_pass(self):
        name = "s" + "k-telecom-billing-gateway"  # assembled: a plain sk- grep would flag it
        text = self.base.replace("**Toplevel:** /home/u/sample-project", f"**Toplevel:** /home/u/dev/{name}")
        self.assertPasses(self.run_text(text))
        text = set_section(self.base, "Session State", state_section(branch="feature/s" + "k-telecom-billing-integration"))
        self.assertPasses(self.run_text(text))

    def test_M1_sk_tail_needs_both_a_digit_and_an_upper_case_letter(self):
        cases = (("sk-" + "abc1" * 6, False), ("sk-" + "abcD" * 6, False), ("sk-" + "ab" + "c1D" * 6, True))
        for token, secret in cases:
            with self.subTest(token=token[:6], secret=secret):
                proc = self.run_text(self.with_note(f"Set the variable to {token} before the run.")[0])
                if secret:
                    self.assertFailsWith(proc, "secret-like value (sk- API key)")
                else:
                    self.assertPasses(proc)

    def test_L7_secret_block_comes_before_every_other_failure_block(self):
        text = set_section(self.base, "What Has NOT Been Tried Yet", f"- Try {TOKEN} on the mirror before the release run")
        text = text.replace("**Toplevel:** /home/u/sample-project", "**Toplevel:** sample-project")
        text = set_section(text, "Decisions Made", "We chose X.")
        proc = self.run_text(text)
        self.assertFailsWith(proc, "secret-like value (GitHub token)")
        heads = [ln for ln in proc.stdout.splitlines() if ln.startswith("[FAIL]")]
        self.assertEqual(len(heads), 4, proc.stdout)
        self.assertIn("secret-like value(s):", heads[0])


# --- 18.1: private key blocks -------------------------------------------------------------------------
# The header is assembled and the body is base64-looking filler: no file here holds a key.
KEY_BEGIN = "-----BEGIN " + "OPENSSH PRIVATE" + " KEY-----"
KEY_END = "-----END " + "OPENSSH PRIVATE" + " KEY-----"


def key_body(lines=4, width=70):
    return [(f"Qm{i}x" + "Zk9+" * 20)[:width] for i in range(lines)]


class PrivateKeyTest(CheckerCase):
    def with_note(self, body_lines):
        """The valid fixture with `body_lines` as Environment & Setup Notes, and the first line's number."""
        text = set_section(self.base, "Environment & Setup Notes", "\n".join(body_lines), sep=False)
        return text, text.split("\n").index(body_lines[0]) + 1

    def message(self, a, b):
        return f"secret-like value (private key block) on lines {a}-{b}; replace the whole block with REDACTED"

    def assertNoKey(self, proc):
        out = proc.stdout + proc.stderr + (self.tmp / "runs.jsonl").read_text(encoding="utf-8")
        for line in key_body():
            self.assertNotIn(line[:12], out)

    def test_H1_whole_block_fails_with_its_line_range(self):
        block = ["Deploy key:", KEY_BEGIN] + key_body() + [KEY_END, "Rotate it after the run."]
        text, n = self.with_note(block)
        proc = self.run_text(text)
        self.assertFailsWith(proc, self.message(n + 1, n + 6))
        self.assertEqual(proc.stdout.count("secret-like value ("), 1, proc.stdout)
        self.assertNoKey(proc)

    def test_H1_block_without_end_runs_to_the_end_of_the_file(self):
        text, n = self.with_note([KEY_BEGIN] + key_body())
        last = len(text.rstrip("\n").split("\n"))
        proc = self.run_text(text)
        self.assertFailsWith(proc, self.message(n, last))
        self.assertNoKey(proc)

    def test_H1_masking_only_the_header_still_fails(self):
        text, n = self.with_note(["REDACTED"] + key_body(2) + [KEY_END])
        proc = self.run_text(text)
        self.assertFailsWith(proc, self.message(n + 1, n + 3))
        self.assertNotIn("no secret-like values", proc.stdout)

    def test_H1_body_left_without_begin_or_end_fails(self):
        text, n = self.with_note(["REDACTED"] + key_body(3) + ["Rotate it after the run."])
        self.assertFailsWith(self.run_text(text), self.message(n + 1, n + 3))

    def test_H1_body_rule_needs_three_lines_of_64_characters(self):
        for lines, width, secret in ((2, 70, False), (3, 63, False), (3, 64, True)):
            with self.subTest(lines=lines, width=width):
                proc = self.run_text(self.with_note(["Notes:"] + key_body(lines, width))[0])
                if secret:
                    self.assertFailsWith(proc, "secret-like value (private key block)")
                else:
                    self.assertPasses(proc)

    def test_H1_key_inside_an_item_is_not_printed(self):
        item = "\n".join(["- Try the deploy key for the mirror:", "  " + KEY_BEGIN]
                         + ["  " + ln for ln in key_body()] + ["  " + KEY_END])
        text = set_section(self.base, "What Has NOT Been Tried Yet", item)
        proc = self.run_text(text)
        self.assertFailsWith(proc, "what/why/how", "secret-like value (private key block)")
        self.assertIn("Try the deploy key for the mirror: REDACTED", proc.stdout)
        self.assertNoKey(proc)

    def test_H1_block_replaced_with_redacted_passes(self):
        proc = self.run_text(self.with_note(["Deploy key:", "REDACTED"])[0])
        self.assertPasses(proc)
        self.assertIn("no secret-like values", proc.stdout)


class SecretChainTest(CheckerCase):
    """F1: a token copied into Goal (carried) can be masked with REDACTED without breaking the chain."""
    chain = GoalChainTest.chain

    def setUp(self):
        super().setUp()
        self.prev_text = PREVIOUS.read_text(encoding="utf-8")
        self.prev = self.tmp / "previous.md"

    def goal(self, secret):
        return f'Make the sync job survive timeouts. User: "use the key {secret} for the mirror"'

    def test_F1_masking_a_carried_token_is_not_a_change(self):
        proc = self.chain(goal_kw=dict(goal=self.goal("REDACTED")), prev_kw=dict(goal=self.goal(TOKEN)))
        self.assertPasses(proc)

    def test_F1_masking_a_carried_token_in_constraints_is_not_a_change(self):
        prev = dict(constraints=f"never push with {TOKEN}")
        self.assertPasses(self.chain(goal_kw=dict(constraints="never push with REDACTED"), prev_kw=prev))

    def test_F1_carried_token_kept_fails_as_a_secret_not_as_a_change(self):
        proc = self.chain(goal_kw=dict(goal=self.goal(TOKEN)), prev_kw=dict(goal=self.goal(TOKEN)))
        self.assertFailsWith(proc, "secret-like value (GitHub token)")
        self.assertNotIn("changed without a Changes entry", proc.stdout)
        self.assertNotIn(TOKEN, proc.stdout)

    def test_F1_masking_does_not_excuse_another_change(self):
        cur = dict(goal=self.goal("REDACTED") + " and the queue")
        proc = self.chain(goal_kw=cur, prev_kw=dict(goal=self.goal(TOKEN)))
        self.assertFailsWith(proc, "Goal (carried) changed without a Changes entry")
        self.assertNotIn(TOKEN, proc.stdout)

    def test_L6_goal_comparison_masks_both_sides_itself(self):
        # Called directly, so neither side was masked upstream (main and read_lines mask in the real run).
        mod = load_checker()
        raw_read = lambda path: path.read_text(encoding="utf-8").split("\n")
        for cur_secret, prev_secret, patch in ((TOKEN, "REDACTED", False), ("REDACTED", TOKEN, True)):
            with self.subTest(current=cur_secret[:3], previous=prev_secret[:3]):
                self.prev.write_text(set_section(self.prev_text, "Goal (carried)", goal_section(goal=self.goal(prev_secret))),
                                     encoding="utf-8", newline="\n")
                cur = self.base.replace("**Continues:** none", f"**Continues:** {self.prev}")
                cur = set_section(cur, "Goal (carried)", goal_section(goal=self.goal(cur_secret)))
                if patch:
                    mod.read_lines = raw_read
                self.assertEqual(mod.goal_failures(cur.split("\n")), [])


class CrashSecretTest(CheckerCase):
    def test_L6_traceback_tail_is_masked(self):
        path = self.tmp / "h.md"
        path.write_text(self.base, encoding="utf-8", newline="\n")
        code = (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('c', {str(CHECKER)!r})\n"
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
            "def boom(lines): raise RuntimeError('bad value ' + sys.argv[1])\n"
            "mod.decisions_failures = boom\n"
            f"sys.exit(mod.run([{str(path)!r}]))\n"
        )
        proc = subprocess.run([sys.executable, "-c", code, TOKEN], capture_output=True, text=True,
                              encoding="utf-8", env=self.env())
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("RuntimeError: bad value REDACTED", proc.stderr)
        self.assertNotIn(TOKEN, proc.stderr)


# --- 17.4: Constraints in Goal (carried) --------------------------------------------------------------
class ConstraintsTest(CheckerCase):
    chain = GoalChainTest.chain

    def setUp(self):
        super().setUp()
        self.prev_text = PREVIOUS.read_text(encoding="utf-8")
        self.prev = self.tmp / "previous.md"

    def four_keys(self, text):
        return "\n".join(ln for ln in text.split("\n") if not ln.startswith("- **Constraints:**"))

    def test_C1_fixtures_carry_constraints_between_done_when_and_changes(self):
        keys = [m.group(1) for m in re.finditer(r"^- \*\*(.+?):\*\*", goal_section(), re.M)]
        self.assertEqual(keys, ["Origin", "Goal", "Done-when", "Constraints", "Changes"])
        self.assertIn(goal_section(), self.base)

    def test_C1_missing_constraints_fails(self):
        self.assertFailsWith(self.run_text(self.four_keys(self.base)), "Goal (carried) lacks Constraints")

    def test_C1_constraints_none_passes(self):
        self.assertPasses(self.run_text(set_section(self.base, "Goal (carried)", goal_section(constraints="none"))))

    def test_C1_four_key_previous_still_compares_goal(self):
        prev_text = self.four_keys(self.prev_text)
        self.assertPasses(self.chain(prev_text=prev_text))
        proc = self.chain(goal_kw=dict(goal="A drifted goal"), prev_text=prev_text)
        self.assertFailsWith(proc, "Goal (carried) changed without a Changes entry")

    def test_C1_constraint_appended_passes(self):
        self.assertPasses(self.chain(goal_kw=dict(constraints=f"{CONSTRAINTS}; keep events in order")))

    def test_C1_constraint_added_after_none_passes(self):
        self.assertPasses(self.chain(goal_kw=dict(constraints="keep events in order"), prev_kw=dict(constraints="none")))

    def test_C1_constraint_removed_or_rewritten_without_changes_entry_fails(self):
        with self.subTest("a left-out entry is nowhere"):
            self.assertFailsWith(self.chain(goal_kw=dict(constraints="none")), "Constraints " + KEPT)
        store_history(self.home, [history_row("constraint", e) for e in CONSTRAINTS.split("; ")])
        for value in ("edit src/sync.py only", "none", "edit src/sync.py and src/queue.py; keep the queue schema unchanged",
                      f"keep events in order; {CONSTRAINTS}"):
            with self.subTest(constraints=value):  # not compared with the previous file; the history file holds them
                self.assertPasses(self.chain(goal_kw=dict(constraints=value)))

    def test_C1_constraint_removed_with_a_changes_entry_naming_constraints_passes(self):
        change = '2026-11-09 "the queue schema may change now" : Constraints: keep the queue schema unchanged → removed'
        store_history(self.home, [history_row("constraint", "keep the queue schema unchanged")])  # the removed entry
        self.assertPasses(self.chain(goal_kw=dict(constraints="edit src/sync.py only", changes=change)))

    def test_C1_quoted_goal_change_does_not_drop_constraints(self):
        kw = dict(goal="Sync job and queue. User: \"also cover the queue\"", changes=CHANGE_1, constraints="none")
        with self.subTest("the earlier entries are nowhere"):
            self.assertFailsWith(self.chain(goal_kw=kw), "Constraints " + KEPT)
        with self.subTest("the earlier entries are in the history file"):
            store_history(self.home, [history_row("constraint", e) for e in CONSTRAINTS.split("; ")])
            self.assertPasses(self.chain(goal_kw=kw))

    def test_M3_a_new_entry_after_one_entry_passes(self):
        prev = dict(constraints="edit src/sync.py only")
        self.assertPasses(self.chain(goal_kw=dict(constraints="edit src/sync.py only; keep events in order"), prev_kw=prev))

    def test_M3_text_glued_onto_the_last_entry_fails(self):
        # String prefix would pass all of these; the rule compares whole `; ` entries.
        cases = ((CONSTRAINTS, f"{CONSTRAINTS} and the table"),
                 ("edit src/sync.py only", "edit src/sync.py only, and keep events in order"),
                 ("edit src/sync.py only", "edit src/sync.py only (until Friday)"))
        with self.subTest("the earlier entry is nowhere"):
            proc = self.chain(goal_kw=dict(constraints=cases[0][1]), prev_kw=dict(constraints=cases[0][0]))
            self.assertFailsWith(proc, "Constraints " + KEPT)
        store_history(self.home, [history_row("constraint", e) for before, _ in cases for e in before.split("; ")])
        for before, after in cases:
            with self.subTest(after=after[-24:]):
                proc = self.chain(goal_kw=dict(constraints=after), prev_kw=dict(constraints=before))
                self.assertPasses(proc)

    def test_L3_none_words_are_no_entries(self):
        for word in ("없음", "None", "NONE", "none"):
            with self.subTest(previous=word):
                proc = self.chain(goal_kw=dict(constraints="keep events in order"), prev_kw=dict(constraints=word))
                self.assertPasses(proc)

    def test_L6_an_older_changes_entry_naming_constraints_does_not_excuse_a_new_drop(self):
        old = '2026-11-08 "the schema rule stays" : Constraints: edit src/sync.py only → kept'
        with self.subTest("the dropped entry is nowhere"):
            proc = self.chain(goal_kw=dict(constraints="edit src/sync.py only", changes=old), prev_kw=dict(changes=old))
            self.assertFailsWith(proc, "Constraints " + KEPT)
        with self.subTest("the dropped entry is in the history file"):
            store_history(self.home, [history_row("constraint", "keep the queue schema unchanged")])
            proc = self.chain(goal_kw=dict(constraints="edit src/sync.py only", changes=old), prev_kw=dict(changes=old))
            self.assertPasses(proc)


# --- L-3: the template fixture is the current command template ----------------------------------------
class TemplateFixtureTest(unittest.TestCase):
    def test_L3_template_fixture_equals_the_command_template(self):
        doc = (ROOT / "skills" / "handoff" / "steps" / "format.md").read_text(encoding="utf-8")
        m = re.search(r"^## Session File Format\n\n```markdown\n(.*?)\n```\n", doc, re.S | re.M)
        self.assertIsNotNone(m, "skills/handoff/steps/format.md has no Session File Format code block")
        self.assertEqual(TEMPLATE.read_text(encoding="utf-8"), m.group(1) + "\n",
                         "re-extract tests/fixtures/check/template.md from skills/handoff/steps/format.md")

    def test_L3_fixtures_carry_an_absolute_origin(self):
        for fixture in (VALID, PREVIOUS):
            with self.subTest(fixture=fixture.name):
                self.assertNotIn("this file", fixture.read_text(encoding="utf-8"))


# --- R5/R6: run log signals (fail_codes, handoff_bytes, project) -----------------------------------
BASE_COMMIT = "0970c2363cbef5af0ad8992e2d81893f950b2da0"
BASE_SNAPSHOTS = ROOT / "tests" / "fixtures" / "base"  # scripts/ files of older commits, copied from the original repository
BODY_SENTINEL = "body" + "sentinel" + "-7731"


def tail_record(path):
    return json.loads(path.read_text(encoding="utf-8").splitlines()[-1])


class SignalCase(CheckerCase):
    def record(self, proc=None):
        """The last run-log record of this test's runs.jsonl."""
        return tail_record(self.tmp / "runs.jsonl")

    def codes_of(self, text, **kw):
        self.run_text(text, **kw)
        return self.record()["fail_codes"]

    def call_run(self, argv):
        """checker.run(argv) in this process: (exit code, stdout, stderr, module)."""
        mod = load_checker()
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "HANDOFF_LOG": str(self.tmp / "runs.jsonl")}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            os.environ.pop("HANDOFF_CALLER", None)
            code = mod.run(argv)
        return code, out.getvalue(), err.getvalue(), mod

    def records(self):
        path = self.tmp / "runs.jsonl"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def write(self, text, name="h.md"):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8", newline="\n")
        return path


class FailCodeTest(SignalCase):
    def with_note(self, lines):
        return set_section(self.base, "Environment & Setup Notes", "\n".join(lines), sep=False)

    def test_R5_pass_gives_empty_object(self):
        self.assertPasses(self.run_text(self.base, args=("--git", "yes")))
        self.assertEqual(self.record()["fail_codes"], {})

    def test_R5_secret_code_by_kind(self):
        text = self.with_note([f"Set the variable to {TOKEN} before the run."])
        self.assertEqual(self.codes_of(text), {"secret:github-token": 1})
        self.assertNotIn(TOKEN, (self.tmp / "runs.jsonl").read_text(encoding="utf-8"))

    def test_R5_private_key_block_code(self):
        text = self.with_note(["Deploy key:", KEY_BEGIN] + key_body() + [KEY_END])
        self.assertEqual(self.codes_of(text), {"secret:private-key-block": 1})

    def test_R5_item_code_names_section(self):
        item = "- the retry design is still open and nothing here says why or how to start it at all"
        text = set_section(self.base, "What Has NOT Been Tried Yet", item)
        self.assertEqual(self.codes_of(text), {"item-incomplete:what-has-not-been-tried-yet": 1})
        text = set_section(self.base, "Decisions Made", item)
        self.assertIn("item-incomplete:decisions-made", self.codes_of(text))

    def test_R5_decisions_table_code(self):
        text = set_section(self.base, "Decisions Made", decisions_table([("a", "", "c")]))
        self.assertEqual(self.codes_of(text), {"decisions-table": 1})

    def test_R5_contract_codes(self):
        no_toplevel = self.base.replace("**Toplevel:** /home/u/sample-project\n", "")
        self.assertEqual(self.codes_of(no_toplevel), {"contract-toplevel": 1})
        next_step = set_section(self.base, "Exact Next Step", "[next step]")
        self.assertEqual(self.codes_of(next_step), {"contract-next-step": 1})
        no_state = without_section(self.base, "Session State")
        self.assertEqual(self.codes_of(no_state, args=("--git", "yes")), {"contract-session-state": 1})
        no_key = set_section(self.base, "Goal (carried)", goal_section(omit=("Constraints",)))
        self.assertEqual(self.codes_of(no_key), {"contract-goal-missing": 1})
        no_goal = without_section(self.base, "Goal (carried)")
        self.assertEqual(self.codes_of(no_goal), {"contract-goal-missing": 1})
        prev = self.write(PREVIOUS.read_text(encoding="utf-8"), "previous.md")
        cur = self.base.replace("**Continues:** none", f"**Continues:** {prev}")
        drift = set_section(cur, "Goal (carried)", goal_section(goal='A different goal. User: "new"'))
        self.assertEqual(self.codes_of(drift), {"contract-goal-drift": 1})

    def test_R5_chain_codes(self):
        gone = self.tmp / "no-such-handoff.md"
        text = self.base.replace("**Continues:** none", f"**Continues:** {gone}")
        self.assertEqual(self.codes_of(text), {"contract-continues": 1})
        hist = self.tmp / "history.md"
        hist.write_text("no keys here\n", encoding="utf-8")
        closed = self.base.replace("\n## Exact Next Step", f"\n## Closed (pointers)\n\n- 1 items closed → {hist} (keys: zz)\n\n---\n\n## Exact Next Step", 1)
        self.assertEqual(self.codes_of(closed), {"contract-closed": 1})

    def test_R5_live_chain_code(self):
        prev = PREVIOUS.read_text(encoding="utf-8")
        prev = set_section(prev, "Session State", state_section(subagents=live_item("lost-one", item_id="zz9")))
        path = self.write(prev, "previous.md")
        cur = self.base.replace("**Continues:** none", f"**Continues:** {path}")
        self.assertEqual(self.codes_of(cur), {"contract-live-chain": 1})

    def test_R5_codes_are_in_vocabulary(self):
        mod = load_checker()
        token_note = self.with_note([f"Use {TOKEN} and {SECRETS[5][1]} here.", KEY_BEGIN] + key_body() + [KEY_END])
        inputs = [
            token_note,
            self.base.replace("**Toplevel:** /home/u/sample-project\n", ""),
            set_section(self.base, "Exact Next Step", "[next step]"),
            set_section(self.base, "Decisions Made", decisions_table([("a", "", "c")])),
            set_section(self.base, "What Has NOT Been Tried Yet", "- " + "word " * 12),
            without_section(self.base, "Session State"),
            TEMPLATE.read_text(encoding="utf-8"),
        ]
        seen = set()
        for n, text in enumerate(inputs):
            with self.subTest(n=n):
                codes = self.codes_of(text, args=("--git", "yes"))
                self.assertTrue(codes, "expected at least one code")
                for code in codes:
                    self.assertIn(code, mod.FAIL_CODES)
                seen.update(codes)
        self.assertTrue({"secret:github-token", "secret:aws-access-key", "secret:private-key-block"} <= seen, seen)
        for code in mod.FAIL_CODES:
            self.assertRegex(code, r"^[a-z0-9]+(?:-[a-z0-9]+)*(?::[a-z0-9]+(?:-[a-z0-9]+)*)?$")

    def test_R5_exit2_codes(self):
        proc = subprocess.run([sys.executable, str(CHECKER)], capture_output=True, text=True,
                              encoding="utf-8", env=self.env())
        self.assertEqual(proc.returncode, 2)
        rec = self.record()
        self.assertEqual((rec["fail_codes"], rec["handoff_bytes"]), ({"usage": 1}, None))
        proc = subprocess.run([sys.executable, str(CHECKER), str(self.tmp / "nope.md")], capture_output=True,
                              text=True, encoding="utf-8", env=self.env())
        self.assertEqual(proc.returncode, 2)
        rec = self.record()
        self.assertEqual((rec["fail_codes"], rec["handoff_bytes"]), ({"unreadable": 1}, None))

    def test_R5_run_resets_RUN(self):
        good = self.write(self.base, "good.md")
        mod = load_checker()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "HANDOFF_LOG": str(self.tmp / "runs.jsonl")}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            os.environ.pop("HANDOFF_CALLER", None)
            self.assertEqual(mod.run([]), 2)  # usage: leaves RUN["fail"] behind
            self.assertEqual(mod.run([str(good), "--git", "yes"]), 0)  # leaves RUN["size"] behind
            self.assertEqual(mod.run([str(self.tmp / "nope.md")]), 2)
        usage, valid, unreadable = [json.loads(x) for x in self.records()]
        self.assertEqual(usage["fail_codes"], {"usage": 1})
        self.assertEqual(valid["fail_codes"], {})
        self.assertEqual(valid["handoff_bytes"], len(self.base.encode("utf-8")))
        self.assertEqual(unreadable["fail_codes"], {"unreadable": 1})
        self.assertIsNone(unreadable["handoff_bytes"])

    def test_R5_log_failure_keeps_exit_code(self):
        bad = self.write(TEMPLATE.read_text(encoding="utf-8"), "bad.md")
        good = self.write(self.base, "good.md")
        for name in ("count_fail_codes", "project_of"):  # the helpers log_run alone uses
            for path, want in ((good, 0), (bad, 1)):
                with self.subTest(helper=name, want=want):
                    mod = load_checker()
                    env = {"HOME": str(self.home), "USERPROFILE": str(self.home),
                           "HANDOFF_LOG": str(self.tmp / "runs.jsonl")}
                    out, err = io.StringIO(), io.StringIO()
                    with mock.patch.dict(os.environ, env), mock.patch.object(mod, name, side_effect=RuntimeError("boom")), \
                            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
                        os.environ.pop("HANDOFF_CALLER", None)
                        code = mod.run([str(path), "--git", "yes"])
                    self.assertEqual(code, want, out.getvalue() + err.getvalue())
                    self.assertEqual(err.getvalue().count("WARNING: run log not written:"), 1, err.getvalue())
                    self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
        self.assertEqual(self.records(), [])

    def test_R5_fail_overrides_parts(self):
        bad = self.write(TEMPLATE.read_text(encoding="utf-8"), "bad.md")
        mod = load_checker()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "HANDOFF_LOG": str(self.tmp / "runs.jsonl")}
        # main() fills RUN["parts"] first, then raises at the size check
        with mock.patch.dict(os.environ, env), mock.patch.object(mod, "SIZE_LIMIT_KIB", None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            os.environ.pop("HANDOFF_CALLER", None)
            code = mod.run([str(bad), "--git", "yes"])
        self.assertEqual(code, 2)
        self.assertEqual(tail_record(self.tmp / "runs.jsonl")["fail_codes"], {"internal": 1})

    def test_R5_unresolvable_home_exit2(self):
        code, out, err, _ = self.call_run(["~nosuchuser_zz/x.md", "--git", "yes"])
        self.assertEqual(code, 2)  # the one documented exception: before, an uncaught exit 1 with a traceback
        self.assertEqual(err.rstrip("\n").splitlines()[-1], "RuntimeError: Could not determine home directory.")
        self.assertNotIn("run log not written", err)  # the record is kept, its path unexpanded
        self.assertEqual([(r["handoff"], r["fail_codes"]) for r in map(json.loads, self.records())],
                         [(str(Path.cwd() / "~nosuchuser_zz" / "x.md"), {"internal": 1})])


class NoCarryOverTests(CheckerCase):
    """A new handoff need not carry the Constraints and Changes entries or the accumulated items of the previous one
    (handoff_state.py --carry keeps them in the history file); the checks that stay still refuse, and no refusal of
    the removed carry-over checks is printed. Expected history lines are built here with hashlib."""
    FAILED = "What Did NOT Work (and why)"
    DISCARDED = "Discarded Hypotheses"
    SEP = " " + chr(0xB7) + " "  # the field separator of a history line, also before a pointer
    A = "- **Fixed 1s sleep** - failed because: the queue still overflowed under a 30s outage"
    B = "- **Unbounded retry** - failed because: the worker never gave up on a dead host"
    D = "- **Client-side queue** - rejected because: two writers would race on one file"
    X = "- **Linear backoff** - failed because: retries piled up right after the outage ended"
    NO_REASON = "- **No reason** - it just did not hold"
    GONE = ("Changes lost", "Changes rewrote an entry", "Constraints dropped or rewrote", "of the previous handoff is missing",
            "has no History line, but the previous", "section is missing, but the previous handoff",
            "holds text that is not an item")

    def setUp(self):
        super().setUp()
        self.prev = self.tmp / "previous.md"
        self.today = date.today().isoformat()

    def row(self, kind, text):
        return self.SEP.join((self.today, f"{kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}", kind, text))

    def head(self, path, count):
        return f"History: {path}{self.SEP}{count} entries"

    def at(self, text, number):
        return f"{text}{self.SEP}L{number}"

    def hist(self, rows):
        """The project history file (the one a file without a History line is checked against) holding `rows`."""
        return store_history(self.home, rows)

    def put(self, text, title, lines):
        """`text` with the body of `## <title>` replaced by `lines` (the section is added when `text` has none)."""
        if f"## {title}" not in text.split("\n"):
            text = text.replace("## What Has NOT Been Tried Yet\n", f"## {title}\n\n---\n\n## What Has NOT Been Tried Yet\n", 1)
        return set_section(text, title, "\n".join(lines))

    def goal(self, text, **kw):
        return set_section(text, "Goal (carried)", goal_section(**kw))

    def pair(self, prev_text, text):
        """Check `text` continuing a previous handoff `prev_text`."""
        self.prev.write_text(prev_text, encoding="utf-8", newline="\n")
        return self.run_text(text.replace("**Continues:** none", f"**Continues:** {self.prev}"))

    def assertOnly(self, proc, needle):
        self.assertFailsWith(proc, needle)
        for gone in self.GONE:
            self.assertNotIn(gone.lower(), proc.stdout.lower(), proc.stdout)

    def test_a_new_file_may_leave_out_the_constraints_and_changes_of_the_previous_one(self):
        prev = self.goal(self.base, constraints=CONSTRAINTS, changes=f"{CHANGE_1} | {CHANGE_2}")
        with self.subTest("left out and not in the history file"):
            proc = self.pair(prev, self.goal(self.base, constraints="none", changes="none"))
            self.assertFailsWith(proc, "Constraints " + KEPT, "Changes " + KEPT)
        self.hist([history_row("constraint", e) for e in CONSTRAINTS.split("; ")]
                  + [history_row("change", e) for e in (CHANGE_1, CHANGE_2)])
        with self.subTest("none"):
            self.assertPasses(self.pair(prev, self.goal(self.base, constraints="none", changes="none")))
        with self.subTest("other constraints"):
            self.assertPasses(self.pair(prev, self.goal(self.base, constraints="keep events in order", changes="none")))

    def test_a_new_file_may_leave_out_the_items_of_the_previous_sections(self):
        with self.subTest("left out and not in the history file"):
            old = self.put(self.put(self.base, self.FAILED, ["", self.B, ""]), self.DISCARDED, ["", self.D, ""])
            proc = self.pair(old, without_section(self.base, self.FAILED))
            self.assertFailsWith(proc, "What Did NOT Work " + KEPT, "Discarded Hypotheses " + KEPT, "Unbounded retry")
        path = self.hist([self.row("did-not-work", self.A), self.row("did-not-work", self.B), self.row("discarded", self.D)])
        prev = self.put(self.base, self.FAILED, ["", self.head(path, 2), self.at(self.A, 1),
                                                 self.at("- **Unbounded retry**", 2), ""])
        prev = self.put(prev, self.DISCARDED, ["", self.head(path, 1), self.at(self.D, 3), ""])
        empty = ["", self.head(path, 0), ""]
        with self.subTest("history lines only"):
            self.assertPasses(self.pair(prev, self.put(self.put(self.base, self.FAILED, empty), self.DISCARDED, empty)))
        with self.subTest("sections left out"):
            self.assertPasses(self.pair(prev, without_section(self.base, self.FAILED)))

    def test_the_checks_that_stay_still_fail(self):
        prev = self.goal(self.base, changes=CHANGE_1)  # an entry and two constraints the new files leave out
        cur = self.goal(self.base, constraints="none", changes="none")
        with self.subTest("new Changes entry without a quote"):
            proc = self.pair(prev, self.goal(self.base, changes=CHANGE_1.replace('"also cover the queue" ', "")))
            self.assertOnly(proc, "Changes entry has no quoted user sentence")
        with self.subTest("goal changed only"):
            proc = self.pair(prev, self.goal(self.base, goal="A drifted goal", constraints="none", changes="none"))
            self.assertOnly(proc, "Goal (carried) changed without a Changes entry")
        with self.subTest("previous Live item missing"):
            text = set_section(cur, "Session State", state_section(subagents=live_item(), runners=None))
            self.assertOnly(self.pair(prev, text), "Live item full-tests (b7f3e2) from the previous handoff is missing")
        path = self.hist([self.row("did-not-work", t) for t in (self.A, self.B, self.NO_REASON)])
        prev = self.put(prev, self.FAILED, ["", self.head(path, 2), self.at(self.A, 1), self.at("- **Unbounded retry**", 2), ""])
        with self.subTest("new item without a reason"):
            text = self.put(cur, self.FAILED, ["", self.head(path, 1), self.at(self.NO_REASON, 3), ""])
            self.assertOnly(self.pair(prev, text), "needs a because: reason")
        with self.subTest("pointer that does not match its history line"):
            text = self.put(cur, self.FAILED, ["", self.head(path, 1), self.at(self.X, 1), ""])
            self.assertOnly(self.pair(prev, text), "does not match its history line")
        with self.subTest("new item without a title or a reason and no History line here"):  # the form check stays
            text = self.put(cur, self.FAILED, ["", "- a loose note without a title or a reason", ""])
            proc = self.pair(prev, text)
            self.assertOnly(proc, "needs a bold title of 1 to 80 characters")
            self.assertIn("needs a because: reason", proc.stdout)

    def test_a_changes_entry_copied_from_the_previous_file_does_not_excuse_a_goal_change(self):
        cases = {"one of two entries": (f"{CHANGE_1} | {CHANGE_2}", CHANGE_2), "the same entry": (CHANGE_1, CHANGE_1)}
        for label, (before, now) in cases.items():
            with self.subTest(label):
                prev = self.goal(self.base, changes=before)
                proc = self.pair(prev, self.goal(self.base, goal='A drifted goal. User: "drift"', changes=now))
                self.assertOnly(proc, "Goal (carried) changed without a Changes entry")


class AccumulatedPointerTest(SignalCase):
    """contract-accumulated: the two accumulated sections in the form handoff_state.py --carry writes (a History line,
    items ending in ` · L<n>`, earlier items shortened to their title), and the Closed (pointers) keys read as the
    second column of a history line. Expected history lines are built here with hashlib, not with the scripts' own
    helpers. A refusal is asserted by its exit code and its run-log count first, its words last."""
    FAILED = "What Did NOT Work (and why)"
    DISCARDED = "Discarded Hypotheses"
    A = "- **Fixed 1s sleep** — failed because: the queue still overflowed under a 30s outage"
    B = "- **Unbounded retry** — failed because: the worker never gave up on a dead host"
    X = "- **Linear backoff** — failed because: retries piled up right after the outage ended"
    D = "- **Client-side queue** — rejected because: two writers would race on one file"
    A_SHORT = "- **Fixed 1s sleep**"
    B_SHORT = "- **Unbounded retry**"
    X_SHORT = "- **Linear backoff**"
    CITE_SPOTS = {
        "Session State": "    after-return: fold the findings into the Decisions table",
        "Exact Next Step": "Run `python -m unittest tests.test_sync` and read the first failure.",
        "What Has NOT Been Tried Yet": "how: add random(0, delay) in src/sync.py",
        "Blockers & Open Questions": "No active blockers.",
    }

    def setUp(self):
        super().setUp()
        self.today = date.today().isoformat()
        # the Korean words for "user" and "decision", built from code points so this file keeps to ASCII
        self.user = chr(0xC0AC) + chr(0xC6A9) + chr(0xC790)
        self.mark = " (" + self.user + " " + chr(0xACB0) + chr(0xC815) + ")"

    # --- helpers -----------------------------------------------------------
    def row(self, kind, text):
        return f"{self.today} · {kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]} · {kind} · {text}"

    def hist(self, rows, name="history.md"):
        path = self.tmp / name
        path.write_bytes(("\n".join(rows) + "\n").encode("utf-8"))
        return path

    def body(self, path, items, n=None):
        return ["", f"History: {path} · {len(items) if n is None else n} entries", *items, ""]

    def put(self, text, title, lines):
        """`text` with the body of `## <title>` replaced by `lines`; the section is added before What Has NOT Been
        Tried Yet when `text` has none (valid.md has no Discarded Hypotheses)."""
        if f"## {title}" not in text.split("\n"):
            text = text.replace("## What Has NOT Been Tried Yet\n", f"## {title}\n\n---\n\n## What Has NOT Been Tried Yet\n", 1)
        return set_section(text, title, "\n".join(lines))

    def chain(self, prev_text, text, name="prev.md"):
        """`text` continuing a previous handoff `prev_text` written to the temporary folder."""
        prev = self.write(prev_text, name)
        return text.replace("**Continues:** none", f"**Continues:** {prev}")

    def pair(self, new_items=None, prev_items=None, rows=None):
        """The default pair: the previous handoff holds A and B shortened (history lines 1 and 2), this file holds them
        and a new item X in full (line 3). (this file's text, history path)."""
        path = self.hist(rows if rows is not None else [self.row("did-not-work", t) for t in (self.A, self.B, self.X)])
        if prev_items is None:
            prev_items = [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2"]
        if new_items is None:
            new_items = prev_items + [f"{self.X} · L3"]
        prev = self.put(self.base, self.FAILED, self.body(path, prev_items))
        return self.chain(prev, self.put(self.base, self.FAILED, self.body(path, new_items))), path

    def cite(self, text, section, number, arrow="→"):
        spot = self.CITE_SPOTS[section]
        self.assertIn(spot, text)
        return text.replace(spot, f"{spot} {arrow}L{number}", 1)

    def outcome(self, text, checker=CHECKER):
        path = self.write(text, "handoff.md")
        proc = subprocess.run([sys.executable, str(checker), str(path)], capture_output=True, text=True,
                              encoding="utf-8", env=self.env())
        return proc, self.record()["fail_codes"]

    def assertRefused(self, text, count, *fragments, code="contract-accumulated", checker=CHECKER):
        proc, codes = self.outcome(text, checker)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(codes, {code: count}, proc.stdout)
        for fragment in fragments:
            self.assertIn(fragment, proc.stdout)
        return proc

    def assertAccepted(self, text):
        proc, codes = self.outcome(text)
        self.assertEqual((proc.returncode, codes), (0, {}), proc.stdout + proc.stderr)
        return proc

    def state(self):
        """scripts/handoff_state.py as a module (with the temporary HOME), to check the shape of an input."""
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            spec = importlib.util.spec_from_file_location("handoff_state_for_accumulated_test",
                                                          ROOT / "scripts" / "handoff_state.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod

    # --- P0: when the check runs ------------------------------------------------
    def test_P0_a_pair_without_history_lines_is_judged_as_before(self):
        with self.subTest("dropped items nowhere"):
            prev = self.put(self.base, self.FAILED, ["", self.A, self.B, self.X, ""])
            self.assertRefused(self.chain(prev, self.base), 2, "What Did NOT Work " + KEPT, "Unbounded retry",
                               "Linear backoff")
        with self.subTest("dropped items"):  # dropped here, kept in the history file
            store_history(self.home, [self.row("did-not-work", t) for t in (self.B, self.X)])
            prev = self.put(self.base, self.FAILED, ["", self.A, self.B, self.X, ""])
            self.assertAccepted(self.chain(prev, self.base))
        with self.subTest("pointer shaped ends"):  # A is written here with a pointer-shaped end: it is in the history file
            store_history(self.home, [self.row("did-not-work", self.A)])
            prev = self.put(self.base, self.FAILED, ["", self.A, ""])
            cur = self.put(self.base, self.FAILED, ["", f"{self.A} · L7", f"{self.X_SHORT} · L3", ""])
            self.assertAccepted(self.chain(prev, cur))
        with self.subTest("no previous"):
            self.assertAccepted(self.put(self.base, self.FAILED, ["", f"{self.X_SHORT} · L7", ""]))
        with self.subTest("one section only"):
            path = self.hist([self.row("discarded", self.D)])
            cur = self.put(self.base, self.FAILED, ["", "a sentence that is not an item", f"{self.X_SHORT} · L9", ""])
            self.assertAccepted(self.put(cur, self.DISCARDED, self.body(path, [f"{self.D} · L1"])))
        with self.subTest("cited text in an old pair"):
            prev = self.put(self.base, self.FAILED, ["", self.A, ""])
            cur = self.cite(self.cite(self.base, "Exact Next Step", 3, "->"), "What Has NOT Been Tried Yet", 4)
            self.assertAccepted(self.chain(prev, cur))

    def test_P0_a_previous_section_with_a_history_line_needs_one_here(self):
        with self.subTest("no history line"):  # the previous items are written here again
            text, _ = self.pair()
            text = self.put(text, self.FAILED, ["", self.A, self.B, self.X, ""])
            self.assertAccepted(text)
        with self.subTest("no history line and the previous items nowhere"):
            text, _ = self.pair()
            self.assertRefused(self.put(text, self.FAILED, ["", self.X, ""]), 2, "What Did NOT Work " + KEPT)
        with self.subTest("valid pair"):
            self.assertAccepted(self.pair()[0])

    def test_P0_a_previous_section_with_a_history_line_needs_the_section(self):
        with self.subTest("section missing and the previous items nowhere"):
            text, _ = self.pair()
            self.assertRefused(without_section(text, self.FAILED), 2, "What Did NOT Work " + KEPT)
        with self.subTest("section missing"):  # the project history file, read without a History line, holds them
            store_history(self.home, [self.row("did-not-work", t) for t in (self.A, self.B)])
            text, _ = self.pair()
            self.assertAccepted(without_section(text, self.FAILED))
        with self.subTest("no items before"):
            path = self.hist([self.row("did-not-work", self.A)])
            prev = self.put(self.base, self.FAILED, self.body(path, []))
            self.assertAccepted(self.chain(prev, without_section(self.base, self.FAILED)))

    def test_P0_a_history_line_here_starts_the_check_without_a_previous_file(self):
        path = self.hist([self.row("did-not-work", self.X)])
        self.assertIn("**Continues:** none", self.base)
        with self.subTest("valid full item"):
            self.assertAccepted(self.put(self.base, self.FAILED, self.body(path, [f"{self.X} · L1"])))
        with self.subTest("missing line"):
            self.assertRefused(self.put(self.base, self.FAILED, self.body(path, [f"{self.X} · L99"])), 1,
                               "does not match its history line")
        with self.subTest("shortened new item"):
            self.assertRefused(self.put(self.base, self.FAILED, self.body(path, [f"{self.X_SHORT} · L1"])), 1,
                               "is new and must be written in full")

    def test_P0_an_unreadable_previous_file_skips_the_comparison(self):
        path = self.hist([self.row("did-not-work", self.X)])
        prev = self.tmp / "prev.md"
        prev.write_bytes(bytes([255, 254]))
        cur = self.put(self.base, self.FAILED, self.body(path, [f"{self.X_SHORT} · L1"]))
        self.assertAccepted(cur.replace("**Continues:** none", f"**Continues:** {prev}"))

    # --- P1 to P3: this file's section -----------------------------------------
    def test_P1_the_history_file_must_exist(self):
        item = [f"{self.X} · L1", f"{self.A} · L2"]
        with self.subTest("relative path"):
            self.hist([self.row("did-not-work", self.X), self.row("did-not-work", self.A)])
            lines = ["", "History: history.md · 2 entries", *item, ""]
            self.assertRefused(self.put(self.base, self.FAILED, lines), 1, "History path is not an existing absolute file")
        with self.subTest("missing file"):
            text = self.put(self.base, self.FAILED, self.body(self.tmp / "gone.md", item))
            self.assertRefused(text, 1, "History path is not an existing absolute file")
        with self.subTest("not a regular file"):  # a device reads as no lines: one refusal, not one per item
            text = self.put(self.base, self.FAILED, self.body(Path(os.devnull), item))
            self.assertRefused(text, 1, "History path is not an existing absolute file")

    def test_P2_every_item_needs_a_pointer(self):
        text, _ = self.pair(new_items=[f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2", self.X])
        lines = text.split("\n")
        self.assertRefused(text, 1, "has no pointer", f"line {lines.index(self.X) + 1}")

    def test_P2_the_pointer_must_name_a_valid_line_of_the_same_kind(self):
        short = [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2"]
        with self.subTest("line missing"):
            self.assertRefused(self.pair(new_items=short + [f"{self.X} · L99"])[0], 1, "does not match its history line")
        with self.subTest("other text"):
            self.assertRefused(self.pair(new_items=short + [f"{self.X} · L1"])[0], 1, "does not match its history line")
        with self.subTest("other kind"):
            rows = [self.row("did-not-work", t) for t in (self.A, self.B, self.X)] + [self.row("discarded", self.X)]
            text, _ = self.pair(new_items=short + [f"{self.X} · L4"], rows=rows)
            self.assertRefused(text, 1, "does not match its history line")
        path = self.hist([self.row("discarded", self.D), self.row("discarded", self.X.replace("failed", "rejected"))])
        with self.subTest("discarded section"):
            self.assertRefused(self.put(self.base, self.DISCARDED, self.body(path, [f"{self.D} · L2"])), 1,
                               "Discarded Hypotheses", "does not match its history line")
        with self.subTest("valid line"):
            self.assertAccepted(self.put(self.base, self.DISCARDED, self.body(path, [f"{self.D} · L1"])))

    def test_P2_a_shortened_item_must_equal_the_shortening_of_its_line(self):
        quoted = f'- **Keep the schema** — failed because: the {self.user} said "keep the queue schema unchanged"'
        plain = "- **Plain title** — failed because: no quotation in this one"
        path = self.hist([self.row("did-not-work", quoted), self.row("did-not-work", plain)])
        prev = self.put(self.base, self.FAILED, ["", quoted, plain, ""])

        def text(items):
            return self.chain(prev, self.put(self.base, self.FAILED, self.body(path, items)))

        with self.subTest("mark needed"):
            self.assertRefused(text(["- **Keep the schema** · L1", "- **Plain title** · L2"]), 1,
                               "does not match its history line")
        with self.subTest("mark not expected"):
            self.assertRefused(text([f"- **Keep the schema**{self.mark} · L1", f"- **Plain title**{self.mark} · L2"]), 1,
                               "does not match its history line")
        with self.subTest("other title"):
            self.assertRefused(text([f"- **Keep the schema**{self.mark} · L1", "- **Other title** · L2"]), 1,
                               "does not match its history line")
        with self.subTest("plain shortened"):
            self.assertAccepted(text([f"- **Keep the schema**{self.mark} · L1", "- **Plain title** · L2"]))

    def test_P2_a_folded_item_is_read_as_one_item(self):
        head, tail = "- **Linear backoff** — failed because: retries piled up", "right after the outage ended"
        path = self.hist([self.row("did-not-work", f"{head} {tail}")])
        self.assertAccepted(self.put(self.base, self.FAILED, self.body(path, [head, f"  {tail} · L1"], n=1)))

    def test_P2_a_cut_history_line_is_refused(self):
        rows = [self.row("did-not-work", t) for t in (self.A, self.B, self.X)]
        with self.subTest("shortened over a cut line"):
            text, _ = self.pair(rows=[rows[0][:-12]] + rows[1:])
            self.assertRefused(text, 2, "does not match its history line",
                               "pointer in the previous handoff does not match")
        with self.subTest("full over a cut line"):
            text, _ = self.pair(rows=rows[:2] + [rows[2][:-12]])
            self.assertRefused(text, 1, "does not match its history line")

    def test_P2_lines_are_counted_by_newline_bytes_only(self):
        odd = "- **Odd line** — failed because: one half" + chr(13) + " and the other half"
        path = self.hist([self.row("did-not-work", odd), self.row("did-not-work", self.X)])
        self.assertIn(bytes([13]), path.read_bytes())
        self.assertAccepted(self.put(self.base, self.FAILED, self.body(path, [f"{self.X} · L2"])))

    def test_P2_a_line_with_a_sample_token_is_compared_as_written(self):
        """An item holding a documented sample key (a token form with EXAMPLE, which --carry stores as written and
        the checker prints as REDACTED) is compared as written; only the messages show the masked text."""
        sample = "AK" + "IA" + "IOSFODNN7" + "EX" + "AMPLE"
        item = f"- **Do not paste {sample} into tests** — failed because: the sample key was rejected"
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], capture_output=True, env=self.env(), check=True)
        (repo / ".git" / "info").mkdir(parents=True, exist_ok=True)  # hofhome-u1: K2
        (repo / ".git" / "info" / "exclude").write_text("/.devenv-handoff/\n", encoding="utf-8")  # hofhome-u1: K2
        hand = self.home / ".claude" / "handoffs"
        hand.mkdir(parents=True)
        base = self.put(self.base, self.DISCARDED, [""])

        def make(name, failed, discarded, prev=None):
            text = self.put(self.put(base, self.FAILED, ["", *failed, ""]), self.DISCARDED, ["", *discarded, ""])
            if prev is not None:
                text = text.replace("**Continues:** none", f"**Continues:** {prev}")
            path = hand / name
            path.write_text(text, encoding="utf-8", newline="\n")
            return path

        def carry(path):
            return subprocess.run([sys.executable, str(ROOT / "scripts" / "handoff_state.py"), str(repo), "--carry",
                                   str(path)], capture_output=True, text=True, encoding="utf-8", env=self.env())

        def check(path):
            return subprocess.run([sys.executable, str(CHECKER), str(path)], capture_output=True, text=True,
                                  encoding="utf-8", env=self.env())

        def runs(path, times):
            return [carry(path).returncode for _ in range(times)] + [check(path).returncode]

        prev = make("s0-session.tmp", [item], [self.D])
        self.assertEqual(check(prev).returncode, 0)
        with self.subTest("s1 new item once"):
            self.assertEqual(runs(make("s1-session.tmp", [self.X], [], prev), 1), [0, 0])
        with self.subTest("s2 carry twice"):
            path = make("s2-session.tmp", [self.X], [], prev)
            self.assertEqual(carry(path).returncode, 0)
            history = [repo / ".devenv-handoff" / "history.md"]  # hofhome-u1: K1
            before = [path.read_bytes()] + [h.read_bytes() for h in history]
            self.assertEqual(runs(path, 1), [0, 0])
            self.assertEqual([path.read_bytes()] + [h.read_bytes() for h in history], before)
        with self.subTest("s3 earlier item written out again"):
            self.assertEqual(runs(make("s3-session.tmp", [item, self.X], [], prev), 1), [0, 0])
        with self.subTest("s4 copied in full without the command"):
            self.assertEqual(runs(make("s4-session.tmp", [item, self.X], [self.D], prev), 0), [0])
        first = make("s5-session.tmp", [item], [self.D])
        with self.subTest("s5 first handoff"):
            self.assertEqual(runs(first, 2), [0, 0, 0])
        with self.subTest("message hides the sample"):
            lines = first.read_text(encoding="utf-8").split("\n")
            lines = [re.sub(r" · L[0-9]+$", "", ln) if sample in ln else ln for ln in lines]
            bare = hand / "s6-session.tmp"
            bare.write_text("\n".join(lines), encoding="utf-8", newline="\n")
            proc = check(bare)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertNotIn(sample, proc.stdout + proc.stderr)  # the value never reaches the output
            self.assertIn("REDACTED", proc.stdout)
        with self.subTest("token without the sample word"):
            token = "AK" + "IA" + "IOSFODNN7" + "QZRTYUV"
            plain = item.replace(sample, token)
            path = self.hist([self.row("did-not-work", plain)], "token-history.md")
            text = self.put(self.base, self.FAILED, self.body(path, [f"{plain} · L1"]))
            proc, _ = self.outcome(text)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertTrue(proc.stdout.startswith("[FAIL]") and "secret-like" in proc.stdout.split("\n")[0], proc.stdout)
            self.assertNotIn(token, proc.stdout + proc.stderr)
        with self.subTest("old pair with a sample item"):
            old = self.put(self.base, self.FAILED, ["", item, ""])
            self.assertAccepted(self.chain(old, self.put(self.base, self.FAILED, ["", item, self.X, ""])))

    def test_P3_the_entry_count_must_equal_the_items(self):
        path = self.hist([self.row("did-not-work", self.X), self.row("did-not-work", self.A)])
        items = [f"{self.X} · L1", f"{self.A} · L2"]
        with self.subTest("too many"):
            self.assertRefused(self.put(self.base, self.FAILED, self.body(path, items, n=3)), 1,
                               "entries but the section has")
        with self.subTest("too few"):
            self.assertRefused(self.put(self.base, self.FAILED, self.body(path, items, n=1)), 1,
                               "entries but the section has")
        with self.subTest("equal"):
            self.assertAccepted(self.put(self.base, self.FAILED, self.body(path, items, n=2)))

    # --- P4: the items of the previous handoff ----------------------------------
    def test_P4_an_item_of_the_previous_handoff_must_still_be_here(self):
        with self.subTest("item dropped"):  # a previous item left out is in the history file: not refused
            text, _ = self.pair(new_items=[f"{self.A} · L1", f"{self.X} · L3"])
            self.assertAccepted(text)
            text, _ = self.pair(new_items=[f"{self.A_SHORT} · L1", f"{self.X} · L3"])
            self.assertAccepted(text)
        with self.subTest("all kept"):
            self.assertAccepted(self.pair()[0])
        with self.subTest("item dropped and not in the history file"):
            other = self.hist([self.row("did-not-work", t) for t in (self.A, self.X)], "other-history.md")
            prev = self.put(self.base, self.FAILED, ["", self.A, self.B, ""])
            text = self.chain(prev, self.put(self.base, self.FAILED, self.body(other, [f"{self.A} · L1", f"{self.X} · L2"])))
            self.assertRefused(text, 1, "What Did NOT Work " + KEPT, "Unbounded retry")

    def test_P4_the_same_title_with_another_text_does_not_stand_in(self):
        first = "- **Same** — failed because: the first reason"
        second = "- **Same** — failed because: a second reason"
        rows = [self.row("did-not-work", t) for t in (first, self.B, second)]
        text, _ = self.pair(prev_items=["- **Same** · L1"], new_items=[f"{second} · L3"], rows=rows)
        self.assertAccepted(text)  # a new item in full; the previous one stays in the history file
        with self.subTest("the previous one not in the history file"):
            other = self.hist([self.row("did-not-work", second)], "other-history.md")
            prev = self.put(self.base, self.FAILED, ["", first, ""])
            text = self.chain(prev, self.put(self.base, self.FAILED, self.body(other, [f"{second} · L1"])))
            self.assertRefused(text, 1, "What Did NOT Work " + KEPT, "the first reason")

    def test_P4_every_item_of_an_old_format_previous_handoff_must_be_here(self):
        c = "- **Short timeout** — failed because: the job gave up before the host came back"
        d = "- **Ends like a pointer** — failed because: the text itself ends this way · L7"
        path = self.hist([self.row("did-not-work", t) for t in (self.A, self.B, c, d)])
        old = self.put(self.base, self.FAILED, ["", self.A, self.B, c, ""])

        def text(prev, items):
            return self.chain(prev, self.put(self.base, self.FAILED, self.body(path, items)))

        with self.subTest("one missing"):  # Short timeout is in the history file
            self.assertAccepted(text(old, [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2"]))
        with self.subTest("one missing and not in the history file"):
            other = self.hist([self.row("did-not-work", t) for t in (self.A, self.B)], "other-history.md")
            cur = self.put(self.base, self.FAILED, self.body(other, [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2"]))
            self.assertRefused(self.chain(old, cur), 1, "What Did NOT Work " + KEPT, "Short timeout")
        with self.subTest("all present"):
            self.assertAccepted(text(old, [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2", "- **Short timeout** · L3"]))
        with self.subTest("pointer shaped old item"):
            prev = self.put(self.base, self.FAILED, ["", self.A, d, ""])
            self.assertAccepted(text(prev, [f"{self.A_SHORT} · L1", "- **Ends like a pointer** · L4"]))
            self.assertRefused(text(prev, [f"{self.A_SHORT} · L1", "- **Ends like a pointer** · L3"]), 1,
                               "does not match its history line")

    def test_P4_the_previous_history_file_must_be_readable(self):
        path = self.hist([self.row("did-not-work", t) for t in (self.A, self.B, self.X)])
        new = self.put(self.base, self.FAILED,
                       self.body(path, [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2", f"{self.X} · L3"]))
        with self.subTest("previous history missing"):
            prev = self.put(self.base, self.FAILED,
                            self.body(self.tmp / "gone.md", [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2"]))
            self.assertRefused(self.chain(prev, new), 1, "history file of the previous handoff cannot be read")
        with self.subTest("previous pointer off"):
            prev = self.put(self.base, self.FAILED, self.body(path, [f"{self.A_SHORT} · L9", f"{self.B_SHORT} · L2"]))
            self.assertRefused(self.chain(prev, new), 1, "pointer in the previous handoff does not match")

    # --- P5: a new item ---------------------------------------------------------
    def test_P5_a_new_item_must_be_in_full(self):
        short = [f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2"]
        with self.subTest("shortened new item"):
            self.assertRefused(self.pair(new_items=short + [f"{self.X_SHORT} · L3"])[0], 1,
                               "is new and must be written in full")
        with self.subTest("full new item"):
            self.assertAccepted(self.pair()[0])
        with self.subTest("revived item in full"):
            self.assertAccepted(self.pair(new_items=[f"{self.A} · L1", short[1], f"{self.X} · L3"])[0])

    def test_P5_a_new_item_keeps_its_title_reason_and_size(self):
        def text(item):
            return self.put(self.base, self.FAILED, self.body(self.hist([self.row("did-not-work", item)]), [f"{item} · L1"]))

        lead = "- **Big** — failed because: "
        around = len(self.row("did-not-work", ""))  # date, key and kind with their separators: the history line's head
        cases = {
            "title of 81": (f"- **{'t' * 81}** — failed because: a long title", "needs a bold title of 1 to 80 characters"),
            "title of 80": (f"- **{'t' * 80}** — failed because: a long title", None),
            "no bold title": ("- Plain words — failed because: no bold title here", "needs a bold title of 1 to 80 characters"),
            "no because": ("- **No reason** — it just did not hold", "needs a because: reason"),
            "because only in the title": ("- **Never do it because: it failed**", "needs a because: reason"),
            "size 2000": (lead + "x" * (2000 - around - len(lead)), None),
            "size 2001": (lead + "x" * (2001 - around - len(lead)), "is over 2000 characters"),
        }
        for label in ("size 2000", "size 2001"):
            self.assertEqual(len(self.row("did-not-work", cases[label][0])), int(label[-4:]))
        for label, (item, fragment) in cases.items():
            with self.subTest(label):
                if fragment is None:
                    self.assertAccepted(text(item))
                else:
                    self.assertRefused(text(item), 1, fragment)

    # --- P6: an open item that leans on an earlier item -------------------------
    def test_P6_a_cited_item_must_be_here_in_full(self):
        text, _ = self.pair()
        with self.subTest("cited in full"):
            self.assertAccepted(self.cite(text, "Exact Next Step", 3))
        with self.subTest("cited shortened"):
            self.assertRefused(self.cite(text, "Exact Next Step", 1), 1, "names an item that is shortened")
        with self.subTest("cited absent"):
            self.assertRefused(self.cite(text, "Exact Next Step", 9), 1, "names an item that is not in the body")
        with self.subTest("each of four sections"):
            for section in self.CITE_SPOTS:
                self.assertRefused(self.cite(text, section, 9), 1, section, "names an item that is not in the body")
                self.assertRefused(self.cite(text, section, 2), 1, section, "names an item that is shortened")
        with self.subTest("ascii arrow"):
            self.assertRefused(self.cite(text, "Exact Next Step", 1, "->"), 1, "names an item that is shortened")
            self.assertRefused(self.cite(text, "Exact Next Step", 9, "->"), 1, "names an item that is not in the body")
        with self.subTest("arrow with a space"):
            self.assertRefused(self.cite(text, "Exact Next Step", 1, "→ "), 1, "names an item that is shortened")
            self.assertAccepted(self.cite(text, "Exact Next Step", 3, "→ "))
        with self.subTest("cite after a sample token"):  # the masked line would swallow the `-` of `->`
            sample = "sk-" + "EX" + "AMPLE" + "1234567890abcdefghij"
            proc = self.assertRefused(self.cite(text, "Exact Next Step", 1, f"{sample}->"), 1,
                                      "names an item that is shortened")
            self.assertNotIn(sample, proc.stdout + proc.stderr)
            self.assertAccepted(self.cite(text, "Exact Next Step", 3, f"{sample}->"))
        with self.subTest("arrow with two spaces"):  # at most one space between the arrow and L<n>
            self.assertAccepted(self.cite(text, "Exact Next Step", 1, "→  "))
            self.assertRefused(self.cite(text, "Exact Next Step", 1, "→ "), 1, "names an item that is shortened")
        with self.subTest("revived and shortened"):
            both, _ = self.pair(new_items=[f"{self.A} · L1", f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2",
                                           f"{self.X} · L3"])
            self.assertAccepted(self.cite(both, "Exact Next Step", 1))

    # --- Closed (pointers): the key is the second column of a history line ------
    def test_closed_key_must_be_the_second_column_of_a_history_line(self):
        def closed(data):
            path = self.tmp / "closed-history.md"
            path.write_bytes(data)
            line = f"- 1 items closed → {path} (keys: zz)"
            return self.base.replace("## What We Are Building\n", f"## Closed (pointers)\n\n{line}\n\n---\n\n## What We Are Building\n", 1)

        refused = {
            "fourth column only": "d · k1 · kind · text · zz · more\n",
            "two columns only": "d · zz\n",
            "padded key": "d ·  zz · e\n",
            "lone cr": "d · zz" + chr(13) + " · e\n",
        }
        accepted = {
            "second column": "d · zz · text\n",
            "later line": "a · b · c\nd · zz · e\n",
            "extra separators": "d · zz · a · b · c\n",
            "crlf and no final newline": "a · b · c" + chr(13) + "\nd · zz · e",
        }
        for label in ("fourth column only", "second column", "later line", "extra separators",
                      "crlf and no final newline", "two columns only", "padded key", "lone cr"):
            with self.subTest(label):
                if label in refused:
                    self.assertRefused(closed(refused[label].encode("utf-8")), 1, "keys not found in", code="contract-closed")
                else:
                    self.assertAccepted(closed(accepted[label].encode("utf-8")))

    # --- structure, vocabulary, cap, loading ------------------------------------
    def test_P2_a_section_head_twice_or_a_stray_line_is_refused(self):
        with self.subTest("head twice"):
            text, path = self.pair()
            again = "\n".join([f"## {self.FAILED}"] + self.body(path, [f"{self.A_SHORT} · L1"]) + ["---", "", ""])
            text = text.replace("## Exact Next Step\n", again + "## Exact Next Step\n", 1)
            self.assertRefused(text, 1, "heading appears more than once")
        with self.subTest("stray line"):
            text, _ = self.pair(new_items=[f"{self.A_SHORT} · L1", "a sentence between the items",
                                           f"{self.B_SHORT} · L2", f"{self.X} · L3"])
            text = text.replace("· 4 entries", "· 3 entries", 1)
            line = text.split("\n").index("a sentence between the items") + 1
            self.assertRefused(text, 1, "is not an item, a folded part of one or the History line", f"line {line}")

    def test_the_check_has_its_own_code_in_the_vocabulary(self):
        text, _ = self.pair(new_items=[f"{self.A_SHORT} · L1", f"{self.B_SHORT} · L2", self.X])
        proc, codes = self.outcome(text)
        self.assertEqual((proc.returncode, codes), (1, {"contract-accumulated": 1}), proc.stdout)
        self.assertIn("contract-accumulated", load_checker().FAIL_CODES)
        proc, codes = self.outcome(self.pair()[0])
        self.assertEqual((proc.returncode, codes), (0, {}), proc.stdout)

    def test_many_problems_in_a_section_show_five_and_a_count(self):
        items = [f"- **Item {n}** — failed because: reason {n}" for n in range(8)]
        path = self.hist([self.row("did-not-work", item) for item in items])
        proc = self.assertRefused(self.put(self.base, self.FAILED, self.body(path, items)), 6,
                                  "and 3 more problems in this section")
        self.assertEqual(proc.stdout.count("has no pointer"), 5)

    def test_the_check_refuses_when_the_state_script_is_missing(self):
        lone = self.tmp / "lone"
        lone.mkdir()
        for name in ("check_handoff.py", "run_log.py"):
            (lone / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        text, _ = self.pair()
        with self.subTest("script missing"):
            for given in (text, self.base):
                self.assertRefused(given, 1, "check unavailable", checker=lone / "check_handoff.py")
        with self.subTest("missing name"):
            source = (ROOT / "scripts" / "handoff_state.py").read_bytes()
            self.assertEqual(source.count(b"def carry_short("), 1)
            (lone / "handoff_state.py").write_bytes(source.replace(b"def carry_short(", b"def carry_short_gone("))
            for given in (text, self.base):
                self.assertRefused(given, 1, "check unavailable", checker=lone / "check_handoff.py")

    def test_P4_text_that_is_not_an_item_in_the_previous_section_is_refused(self):
        numbered = ["1. tried a fixed sleep and the queue overflowed", "2. tried unbounded retry and it never gave up"]
        paragraph = ["We tried a fixed sleep and the queue overflowed,", "then unbounded retry, which never gave up."]
        shapes = {
            "numbered list": numbered,
            "asterisk list": ["* tried a fixed sleep and the queue overflowed", "* tried unbounded retry and it never gave up"],
            "paragraph": paragraph,
        }
        loose = [self.row("did-not-work", line) for lines in shapes.values() for line in lines]
        with self.subTest("not in the history file"):
            other = self.hist([self.row("did-not-work", self.X)], "other-history.md")
            prev = self.put(self.base, self.FAILED, ["", *numbered, ""])
            cur = self.put(self.base, self.FAILED, self.body(other, [f"{self.X} · L1"]))
            self.assertRefused(self.chain(prev, cur), 2, "What Did NOT Work " + KEPT, numbered[0])
        path = self.hist([self.row("did-not-work", self.X)] + loose)  # --carry stores each such line as it is
        store_history(self.home, loose)  # the history file of a file without a History line
        here = self.put(self.base, self.FAILED, self.body(path, [f"{self.X} · L1"]))
        for label, lines in shapes.items():
            with self.subTest(label):  # text of the previous section is not moved here: it is in the history file
                prev = self.put(self.base, self.FAILED, ["", *lines, ""])
                self.assertAccepted(self.chain(prev, here))
        with self.subTest("placeholder only"):
            for word in ("No failed approaches yet.", "None.", chr(0xC5C6) + chr(0xC74C)):
                prev = self.put(self.base, self.FAILED, ["", word, ""])
                self.assertAccepted(self.chain(prev, here))
        prev = self.put(self.base, self.FAILED, ["", *numbered, ""])
        with self.subTest("no history line here"):
            self.assertAccepted(self.chain(prev, self.put(self.base, self.FAILED, ["", self.X, ""])))
        with self.subTest("copied back as old format"):
            state = self.state()
            copies = {
                "numbered list": ["- tried a fixed sleep and the queue overflowed", "- tried unbounded retry and it never gave up"],
                "paragraph": [f"- {paragraph[0]}", f"  {paragraph[1]}"],
            }
            for shape, items in copies.items():
                old = self.put(self.base, self.FAILED, ["", *(numbered if shape == "numbered list" else paragraph), ""])
                text = self.chain(old, self.put(self.base, self.FAILED, ["", self.X, *items, ""]))
                lines = text.split("\n")
                found, hist, bad = state.carry_read(lines, *state.carry_bounds(lines, "What Did NOT Work"))
                self.assertEqual((len(found), hist, bad), (1 + (2 if shape == "numbered list" else 1), None, None))
                self.assertAccepted(text)
        with self.subTest("copied back keeping the history line"):
            text = self.put(self.base, self.FAILED, self.body(path, [f"{self.X} · L1", *numbered], n=1))
            self.assertRefused(self.chain(prev, text), 1, "is not an item, a folded part of one or the History line")


class PartsInputs:
    def lines_of(self):
        gh, aws, slack = SECRETS[0][1], SECRETS[5][1], SECRETS[4][1]
        return [
            ["plain", f"a {slack} b", "x", f"{gh} and {aws}", "y"],
            [KEY_BEGIN] + key_body() + [KEY_END, f"after {gh}"],
            [f"early {aws}", "mid", KEY_BEGIN, *key_body(), KEY_END, f"late {SECRETS[3][1]}", f"EXAMPLE {gh}"],
            [],
            ["nothing secret here"],
        ]

    def contract_texts(self):
        prev = self.write(PREVIOUS.read_text(encoding="utf-8"), "previous.md")
        return [
            self.base, TEMPLATE.read_text(encoding="utf-8"), PREVIOUS.read_text(encoding="utf-8"),
            without_section(self.base, "Session State"), set_section(self.base, "Exact Next Step", "[x]"),
            self.base.replace("**Continues:** none", f"**Continues:** {prev}"),
            set_section(self.base.replace("**Continues:** none", f"**Continues:** {prev}"),
                        "Goal (carried)", goal_section(goal='drift. User: "x"')),
            without_section(self.base, "Goal (carried)"),
        ]


class SecretPartsTest(PartsInputs, SignalCase):
    def test_R5_secret_parts_in_line_order(self):
        mod = load_checker()
        lines = self.lines_of()[2]
        self.assertEqual([kind for kind, _ in mod.secret_parts(lines)],
                         ["AWS access key", "private key block", "sk- API key"])
        same_line = self.lines_of()[0]
        self.assertEqual([kind for kind, _ in mod.secret_parts(same_line)],
                         ["Slack token", "GitHub token", "AWS access key"])

    def test_R5_parts_flatten_to_failures(self):
        mod = load_checker()
        for n, text in enumerate(self.contract_texts()):
            for git in (None, True, False):
                with self.subTest(n=n, git=git):
                    lines = text.split("\n")
                    parts = mod.resume_contract_parts(lines, git, VALID)
                    self.assertEqual(mod.resume_contract_failures(lines, git, VALID),
                                     [m for _, msgs in parts for m in msgs])
                    missing, drift = mod.goal_parts(lines)
                    self.assertEqual(mod.goal_failures(lines), missing + drift)


class SecretPartsBaseTest(PartsInputs, SignalCase):
    """The same functions against the base commit; skipped as a class when it is not available."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.old = base_checker_module(cls)

    def test_R5_secret_parts_flatten_equals_old(self):
        mod = load_checker()
        for n, lines in enumerate(self.lines_of()):
            with self.subTest(n=n):
                self.assertEqual(mod.secret_failures(lines), self.old.secret_failures(lines))
                self.assertEqual([msg for _, msg in mod.secret_parts(lines)], self.old.secret_failures(lines))

    def test_R5_parts_flatten_equals_old(self):
        mod = load_checker()
        for n, text in enumerate(self.contract_texts()):
            for git in (None, True, False):
                with self.subTest(n=n, git=git):
                    lines = text.split("\n")
                    self.assertEqual(self.old.resume_contract_failures(lines, git, VALID),
                                     mod.resume_contract_failures(lines, git, VALID))
                    self.assertEqual(self.old.goal_failures(lines), mod.goal_failures(lines))


class ProjectBytesTest(SignalCase):
    def test_R6_project_from_existing_toplevel(self):
        real = self.tmp / "proj"
        real.mkdir()
        for value, want in ((str(real), str(real)), (str(self.tmp / "nowhere"), None), ("sample-project", None),
                            (str(self.tmp / "h.md"), None), (".", None)):  # `.` is a folder in every cwd
            with self.subTest(value=value):
                (self.tmp / "h.md").write_text("file", encoding="utf-8")
                text = self.base.replace("**Toplevel:** /home/u/sample-project", f"**Toplevel:** {value}")
                self.run_text(text)
                self.assertEqual(self.record()["project"], want)

    def test_R6_handoff_bytes(self):
        text = self.base.replace("sample-project", "샘플-project")
        self.run_text(text, name="h.md")
        self.assertEqual(self.record()["handoff_bytes"], len((self.tmp / "h.md").read_bytes()))
        self.assertNotEqual(len(text), len(text.encode("utf-8")))
        subprocess.run([sys.executable, str(CHECKER), str(self.tmp / "gone.md")], capture_output=True, env=self.env())
        self.assertIsNone(self.record()["handoff_bytes"])

    def test_R6_unstatable_toplevel_gives_null_project(self):
        value = "/" + "a" * 256  # one name over NAME_MAX: is_dir() raises ENAMETOOLONG instead of returning False
        proc = self.run_text(self.base.replace("**Toplevel:** /home/u/sample-project", f"**Toplevel:** {value}"))
        self.assertEqual(len(self.records()), 1, proc.stderr)
        self.assertIsNone(self.record()["project"])

    def test_R6_no_indented_text_in_record(self):
        item = f"- {BODY_SENTINEL} " + "word " * 12
        texts = [
            set_section(self.base, "What Has NOT Been Tried Yet", item),
            set_section(self.base, "Goal (carried)", goal_section(origin=f"{BODY_SENTINEL}/not-absolute")),
            self.with_state(subagents=live_item(BODY_SENTINEL, omit=("does",))),
            self.base.replace("**Continues:** none", f"**Continues:** /no/such/{BODY_SENTINEL}"),
        ]
        for n, text in enumerate(texts):
            with self.subTest(n=n):
                proc = self.run_text(text, args=("--git", "yes"))
                self.assertIn(BODY_SENTINEL, proc.stdout)  # the run did print it
                self.assertEqual(self.record()["exit"], 1)
                self.assertNotIn(BODY_SENTINEL, json.dumps(self.record()))

    def test_R6_line_separator_stays_inside_its_line(self):
        sentinel = "body" + "sentinel" + "-2028"
        text = self.base.replace("**Toplevel:** /home/u/sample-project",
                                 f"**Toplevel:** relative\u2028WARNING: {sentinel} leaked")
        proc = self.run_text(text)
        self.assertIn(sentinel, proc.stdout)  # inside the indented Toplevel message
        self.assertNotIn(sentinel, json.dumps(self.record()))

    def test_R6_tee_splits_on_newline_only(self):
        tee = load_checker()._Tee(io.StringIO())
        self.assertEqual(tee.lines(), [])
        tee.write("  a\u2028b\x85c\x0bd\x0ce\x1cf\x1dg\x1eh\n")
        tee.write("next")
        self.assertEqual(tee.lines(), ["  a\u2028b\x85c\x0bd\x0ce\x1cf\x1dg\x1eh", "next"])


def base_checker_module(cls):
    """The base-commit scripts/check_handoff.py and run_log.py extracted to a temp folder; the module of the former."""
    tmp = tempfile.TemporaryDirectory()
    cls.addClassCleanup(tmp.cleanup)
    for name in ("check_handoff.py", "run_log.py"):
        (Path(tmp.name) / name).write_bytes((BASE_SNAPSHOTS / BASE_COMMIT[:7] / name).read_bytes())
    cls.base_dir = Path(tmp.name)
    spec = importlib.util.spec_from_file_location("check_handoff_base", cls.base_dir / "check_handoff.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BaseStdoutTest(SignalCase):
    # Regression pin of this WU. A WU that changes the checker wording on purpose updates the base commit
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        base_checker_module(cls)

    def both(self, argv):
        env = self.env(HANDOFF_LOG="off")
        old = subprocess.run([sys.executable, str(self.base_dir / "check_handoff.py"), *argv],
                             capture_output=True, text=True, encoding="utf-8", env=env)
        new = subprocess.run([sys.executable, str(CHECKER), *argv],
                             capture_output=True, text=True, encoding="utf-8", env=env)
        return old, new

    def test_R5_stdout_matches_base_checker(self):
        prev = self.write(PREVIOUS.read_text(encoding="utf-8"), "previous.md")
        chain = self.base.replace("**Continues:** none", f"**Continues:** {prev}")
        lost = self.write(set_section(PREVIOUS.read_text(encoding="utf-8"), "Session State",
                                      state_section(subagents=live_item("lost-one", item_id="zz9"))), "lost.md")
        hist = self.tmp / "history.md"
        hist.write_text("no keys here\n", encoding="utf-8")
        cases = {
            "secret": (set_section(self.base, "Environment & Setup Notes", f"Use {TOKEN} and {SECRETS[5][1]}", sep=False),
                       ["--git", "yes"]),
            "decisions": (set_section(self.base, "Decisions Made", decisions_table([("a", "", "c")])), ["--git", "yes"]),
            "goal-drift": (set_section(chain, "Goal (carried)", goal_section(goal='drift. User: "x"')), ["--git", "yes"]),
            "live-chain": (self.base.replace("**Continues:** none", f"**Continues:** {lost}"), ["--git", "yes"]),
            "closed": (self.base.replace("\n## Exact Next Step",
                                         f"\n## Closed (pointers)\n\n- 1 items closed → {hist} (keys: zz)\n\n---\n\n## Exact Next Step", 1),
                       ["--git", "yes"]),
            "no-session-state": (without_section(self.base, "Session State"), ["--git", "yes"]),
        }
        for name, (text, flags) in cases.items():
            with self.subTest(case=name):
                path = self.write(text, f"{name}.md")
                old, new = self.both([str(path), *flags])
                self.assertEqual(old.returncode, 1, old.stdout)
                expected = old.stdout
                if name == "live-chain":  # the one enumerated difference: the live-chain line has a new wording
                    expected = re.sub(r"^(  - Live item .+? from the previous handoff is missing) \(carry it or close it\)$",
                                      lambda m: f"{m.group(1)}: keep an item with id zz9 in a Live field, "
                                                "or list zz9 in a Closed (pointers) keys list",
                                      old.stdout, count=0, flags=re.M)
                    self.assertNotEqual(expected, old.stdout, "the live-chain substitution did not happen")
                    self.assertEqual(expected.count("keep an item with id"), 1)
                expected += STEP_FAILS + "\n"  # hofpart
                self.assertEqual((new.returncode, new.stdout), (old.returncode, expected))
        with self.subTest(case="usage"):
            old, new = self.both([])
            self.assertEqual(old.returncode, 2)
            # the enumerated usage differences: the size line, and the labels and none-word lines in English (2026.11.10-5)
            labels_old = "  - all three labels  what:/\ubb34\uc5c7\uc744  why:/\uc65c  how:/\uc5b4\ub5bb\uac8c   (case-insensitive, Korean or English), or"
            labels_new = "  - all three labels  what:  why:  how:   (case-insensitive; the Korean labels in LABELS count too), or"
            closed_old = "    an existing absolute path and has a ` \u00b7 <key> \u00b7 ` line part for every listed key."
            closed_new = "    an existing absolute path and each listed key is the second ` \u00b7 ` column of one of its lines."
            # the earlier Changes and Constraints entries need not be carried (handoff carry-over), the none-word line
            # of the base included
            none_old = "none or " + chr(0xC5C6) + chr(0xC74C) + " is no entry"
            goal_old = "\n".join([
                "    section, only the keys that file carries are compared: Origin is byte-identical to it, its Changes",
                "    entries are the first entries here unchanged, Goal and Done-when are byte-identical unless Changes",
                "    gained an entry, and its Constraints entries (split at `; `; " + none_old + ") are the first",
                "    entries here, whole and unchanged, unless a new Changes entry names `Constraints:`; a new entry"])
            goal_new = "\n".join([
                "    section, only the keys that file carries are compared: Origin is byte-identical to it, and Goal and",
                "    Done-when are byte-identical unless Changes gained an entry. Its Changes and Constraints entries need",
                "    not be carried here: each is here or in the history file (handoff_state.py --carry stores them there);",
                "    a new Changes entry"])
            expected = (old.stdout.replace("(over 16 KiB)", "(over 24 KiB)").replace(labels_old, labels_new)
                        .replace(goal_old, goal_new).replace(closed_old, closed_new))
            expected += "\n".join([  # hofpart: the paragraph at the end about the `read step:` lines
                "A run ends with one `read step: <path> offset=<o> limit=<l> (<title>)` line (or `(whole file)`) for each section of a",
                "step file of the handoff skill that its failures and warnings need, none when they need none (step_parts.py); the",
                "exit code is unchanged."]) + "\n\n"
            self.assertEqual(old.stdout.count("(over 16 KiB)"), 1)
            self.assertEqual(old.stdout.count(labels_old), 1)
            self.assertEqual(old.stdout.count(goal_old), 1)
            self.assertEqual(old.stdout.count(closed_old), 1)
            self.assertEqual((new.returncode, new.stdout), (old.returncode, expected))
            differing = [1 for a, b in zip(old.stdout.splitlines(), new.stdout.splitlines()) if a != b]
            self.assertEqual(len(differing), 7)
        with self.subTest(case="unreadable"):
            old, new = self.both([str(self.tmp / "nope.md")])
            self.assertEqual(old.returncode, 2)
            self.assertEqual((new.returncode, new.stdout), (old.returncode, old.stdout))


TRANSCRIPT = ROOT / "tests" / "fixtures" / "transcript" / "incident.jsonl"
SID = "00000000-0000-4000-8000-000000000001"  # the fixture's session id
M1 = "Move part C to the second round and ship A and B first."
M2 = "검토자에게는 A와 B 문서만 이슈 목록 없이 먼저 보낸다."
A1 = "A and B now, C later"  # the dialog answer of fixture line 33
CUT_BEFORE, CUT_DELIVERED, FULL = 25, 31, 35  # fixture line counts: before M1·M2 are delivered, after, everything
GATE_BASE = "1c6bbeb"  # the checker before the after-handoff gate
BEFORE_1 = "Keep the old report format for now."  # fixture line 5, the one message before the last /handoff


def user_rec(text, ts="2026-11-09T07:00:00.000Z", **kw):
    """A JSON line of a message the user typed."""
    rec = {"type": "user", "timestamp": ts, "cwd": "/tmp/demo", "sessionId": SID, "origin": {"kind": "human"},
           "message": {"role": "user", "content": text}}
    rec.update(kw)
    return json.dumps(rec, ensure_ascii=False)


def queued_rec(prompt, enqueued="2026-11-09T07:00:00.000Z", kind="human"):
    """A JSON line of a queued message delivered to the session; its timestamps are the enqueue time."""
    return json.dumps({"type": "attachment", "timestamp": enqueued, "sessionId": SID,
                       "attachment": {"type": "queued_command", "prompt": prompt, "commandMode": "prompt",
                                      "origin": {"kind": kind}, "timestamp": enqueued}}, ensure_ascii=False)


def image_prompt(text):
    """A queued prompt as content blocks: the text, then a pasted image (the shape real transcripts carry)."""
    return [{"type": "text", "text": text},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}}]


class AfterHandoffTests(SignalCase):
    def setUp(self):
        super().setUp()
        self.mod = load_checker()
        self.text = self.base.replace("**Continues:** none", f"**Continues:** none\n**Session:** {SID}", 1)
        self.text += f"\n## Before Handoff\n\n- 「{BEFORE_1}」 → unrelated\n"  # the one message before the fixture's /handoff
        self.lines = TRANSCRIPT.read_text(encoding="utf-8").splitlines()

    def put(self, lines):
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{SID}.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return path

    def gate(self, text, **extra):
        return self.run_text(text, args=("--git", "yes"), extra_env={"CLAUDE_CODE_SESSION_ID": SID, **extra})

    def with_after(self, *quotes, text=None):
        body = "\n".join(f"- 「{q}」 → decision: unchanged" for q in quotes)
        return (text or self.text).rstrip("\n") + f"\n\n## After Handoff\n\n{body}\n"

    def texts(self, lines):
        msgs, reason = self.mod.messages_after_handoff(self.put(lines))
        self.assertIsNone(reason)
        return [text for text, _ in msgs]

    def test_AH1_incident_delivered_after_write_fails(self):
        self.put(self.lines[:CUT_DELIVERED])
        proc = self.gate(self.text)
        self.assertFailsWith(proc, '[FAIL] 2 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn(f"\n  - 「{M1}」 (06:54:07Z)\n", proc.stdout)
        self.assertIn(f"\n  - 「{M2}」 (06:55:19Z)\n", proc.stdout)
        self.assertNotIn("(06:55:46Z)", proc.stdout)  # the enqueue time, not the delivery record's
        self.assertNotIn("[PASS]", proc.stdout)

    def test_AH1b_queued_message_with_image_counts(self):
        said = "Ship the screenshot fix first."
        self.put(self.lines[:CUT_BEFORE] + [queued_rec(image_prompt(said), enqueued="2026-11-09T06:55:42.000Z")])
        proc = self.gate(self.text)
        self.assertFailsWith(proc, '[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn(f"\n  - 「{said}」 (06:55:42Z)\n", proc.stdout)
        self.assertPasses(self.gate(self.with_after(said)))

    def test_AH2_undelivered_enqueue_not_counted(self):
        # fix pass 3: the checker's own call names the file, as it does at write time (the transcript holds a
        # tool call before it runs), so the baseline is confirmed and no baseline note is printed
        run = json.dumps({"type": "assistant", "timestamp": "2026-11-09T06:55:50.000Z", "sessionId": SID, "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": "toolu_chk", "name": "Bash", "input": {
                "command": f"devenv-py scripts/check_handoff.py {self.tmp / 'handoff.md'} --git yes"}}]}})
        self.put(self.lines[:CUT_BEFORE] + [run])
        proc = self.gate(self.text)
        self.assertPasses(proc)
        self.assertNotIn("/handoff", proc.stdout)
        self.assertNotIn("WARNING", proc.stdout)

    def test_AH3_reconciled_passes(self):
        self.put(self.lines[:CUT_DELIVERED])
        proc = self.gate(self.with_after(M1, M2))
        self.assertPasses(proc)
        self.assertTrue(proc.stdout.startswith("[PASS]"), proc.stdout)

    def test_AH3b_quoted_in_another_section_fails(self):
        self.put(self.lines[:CUT_DELIVERED])
        notes = "".join(f"- 「{q}」 → decision: unchanged\n" for q in (M1, M2))
        text = self.text.rstrip("\n") + f"\n\n## Notes\n\n{notes}\n## After Handoff\n\n- 「another line」 → decision: unchanged\n"
        self.assertFailsWith(self.gate(text), '[FAIL] 2 user message(s) after the last /handoff are not in "After Handoff":')

    def test_AH4_full_transcript(self):
        self.put(self.lines[:FULL])
        self.assertPasses(self.gate(self.with_after(M1, M2, A1)))

    def test_AH18_dialog_answer_counts(self):
        self.put(self.lines[:FULL])
        proc = self.gate(self.with_after(M1, M2))
        self.assertFailsWith(proc, '[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn(f"\n  - 「{A1}」 (06:56:30Z)\n", proc.stdout)
        self.assertNotIn(M1, proc.stdout)
        self.assertPasses(self.gate(self.with_after(M1, M2, A1)))

    def test_AH18b_answer_quoted_only_inside_another_line_fails(self):
        self.put(self.lines[:FULL])
        text = self.with_after(M1).rstrip("\n") + f"\n- 「{M2}」 → decision: same as the 「{A1}」 answer\n"
        proc = self.gate(text)
        self.assertFailsWith(proc, '[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn(f"\n  - 「{A1}」 (06:56:30Z)\n", proc.stdout)

    def test_AH5_match_rule(self):
        def left(msg, section):
            return [t for t, _ in self.mod.unrecorded([(msg, "2026-11-09T07:00:00.000Z")], section)]
        respaced = "- 「Move part C to the\n  second   round and\tship A and B first.」 → decision: defer C"
        self.assertEqual(left(M1, respaced), [])
        self.assertEqual(left(M1, f"- 「{M1[:39]}」 → decision: unchanged"), [M1])  # 39 characters are not enough
        self.assertEqual(left(M1, f"- 「{M1[:40]}… 」 → decision: unchanged"), [])  # 40 are
        self.assertEqual(left(M1, "- 「another line」 → decision: " + M1), [M1])  # the quote opens with 「
        self.assertEqual(left("A", "- 「「A」안은 버리고 「B」안으로 가자.」 → decision: plan B"), ["A"])  # nested: no line
        self.assertEqual(left("계속", f"- 「{M1}」 → decision: go on with 「계속」"), ["계속"])
        self.assertEqual(left("A", "  - 「A」 → decision: unchanged"), [])  # an indented item still opens one
        twins = [(M1 + " Then C.", "2026-11-09T07:00:00.000Z"), (M1 + " Then D.", "2026-11-09T07:01:00.000Z")]
        self.assertEqual(self.mod.unrecorded(twins, f"- 「{M1}」 → decision: unchanged"), twins[1:])  # one quote each
        self.assertEqual(left(A1, f"- 「{A1}」 → decision: unchanged"), [])
        self.assertEqual(left(A1, f"- 「{A1}, maybe」 → decision: unchanged"), [A1])  # a short message is quoted whole
        self.assertEqual(left("ok", "- 「Ship it after the review」 → decision: keep ok"), ["ok"])
        self.assertEqual(left("ok", "- 「ok」 → decision: unchanged"), [])
        self.assertEqual(left(M2, f"- 「{unicodedata.normalize('NFD', M2)}」 → decision: unchanged"), [])
        self.assertNotEqual(unicodedata.normalize("NFD", M2), M2)

    def test_AH6_classifier_table(self):
        c, h = self.mod.classify_record, {"kind": "human"}
        cmd = "<command-message>handoff</command-message>\n<command-name>/handoff</command-name>"
        def user(content, **kw):
            return {"type": "user", "message": {"role": "user", "content": content}, **kw}
        def skill(name):
            return {"type": "assistant", "message": {"content": [{"type": "text", "text": "x"},
                    {"type": "tool_use", "name": "Skill", "input": {"skill": name}}]}}
        def answer(answers, **kw):
            return user([{"type": "tool_result", "tool_use_id": "t", "content": "answered"}],
                        toolUseResult={"answers": answers}, **kw)
        def att(prompt, kind="human", typ="queued_command"):
            return {"type": "attachment", "attachment": {"type": typ, "prompt": prompt, "origin": {"kind": kind}}}
        pasted = "/Us" + "ers/x/y.md 고쳐"  # a pasted path is a message (assembled: the public scan rejects the literal)
        rows = {
            "user /handoff command": (user(cmd, origin=h), "baseline"),
            "user /handoff command, text blocks, no origin": (user([{"type": "text", "text": "  " + cmd}]), "baseline"),
            "Skill handoff": (skill("handoff"), "baseline"),
            "Skill plugin:handoff": (skill("demo-tools:handoff"), "baseline"),
            "Skill resume-handoff": (skill("resume-handoff"), None),
            "Skill other": (skill("handoff-notes"), None),
            "assistant text only": ({"type": "assistant", "message": {"content": [{"type": "text", "text": cmd}]}}, None),
            "isMeta /handoff command": (user(cmd, origin=h, isMeta=True), None),
            "isMeta text": (user("Base directory for this skill", origin=h, isMeta=True), None),
            "promptSource system": (user("hello", origin=h, promptSource="system"), None),
            "dialog answer": (answer({"q1": "값1", "q2": "값2"}), "message"),
            "dialog answer, list and other values": (answer({"q1": ["a", "b"], "q2": 3, "q3": "c"}), "message"),
            "dialog answers empty dict": (answer({}), None),
            "dialog answers a string": (answer("값1"), None),
            "dialog answers with an empty body": (answer({"q1": 3, "q2": ""}), None),
            "dialog answer blank": (answer({"q": "  "}), None),
            "no origin": (user("Another session reports"), None),
            "origin a string": (user("hello", origin="human"), None),
            "origin peer": (user("hello", origin={"kind": "peer"}), None),
            "tool_result only": (user([{"type": "tool_result", "content": "x"}], origin=h), None),
            "bash tag": (user("<bash-input>ls</bash-input>", origin=h), None),
            "local command tag": (user("  <local-command-stdout>x</local-command-stdout>", origin=h), None),
            "other command": (user("<command-name>/clear</command-name>", origin=h), None),
            "empty": (user("", origin=h), None),
            "blank": (user("  \n ", origin=h), None),
            "pasted path": (user(pasted, origin=h), "message"),
            "xml start": (user("<note>keep this</note>", origin=h), "message"),
            "text blocks": (user([{"type": "text", "text": "keep D"}], origin=h), "message"),
            "queued slash": (att("/review now"), "message"),
            "queued text and image": (att(image_prompt("keep D")), "message"),
            "queued image only": (att(image_prompt("")[1:]), None),
            "queued task notification": (att("<task-notification>x</task-notification>", kind="task-notification"), None),
            "queued empty": (att(""), None),
            "other attachment": (att("x", typ="total_tokens_reminder"), None),
            "attachment null": ({"type": "attachment", "attachment": None}, None),
            "queue operation": ({"type": "queue-operation", "operation": "enqueue", "content": "x"}, None),
            "system": ({"type": "system", "content": "x"}, None),
            "meta record": ({"type": "last-prompt", "lastPrompt": "x"}, None),
        }
        for name, (rec, want) in rows.items():
            with self.subTest(row=name):
                self.assertEqual(c(rec), want)
        self.assertEqual(self.mod.record_text(rows["dialog answer"][0]), "값1 / 값2")
        self.assertEqual(self.mod.record_text(rows["dialog answer, list and other values"][0]), "a, b / c")
        self.assertEqual(self.mod.record_text(rows["pasted path"][0]), pasted)
        self.assertEqual(self.mod.record_text(rows["queued slash"][0]), "/review now")
        self.assertEqual(self.mod.record_text(rows["queued text and image"][0]), "keep D")

    def test_AH7_baseline_reset_by_user(self):
        lines = self.lines[:CUT_DELIVERED]
        self.assertEqual(self.texts(lines[:28] + [lines[15]] + lines[28:]), [M2])

    def test_AH7b_baseline_by_skill_tool_use(self):
        lines = self.lines[:CUT_DELIVERED]
        self.assertEqual(self.texts(lines[:28] + [lines[5]] + lines[28:]), [M2])

    def test_AH7c_last_of_both_wins(self):
        lines, between = self.lines[:CUT_DELIVERED], user_rec("Typed between the two baselines.")
        self.assertEqual(self.texts(lines), [M1, M2])
        self.assertEqual(self.texts(lines[:13] + [between] + lines[13:]), [M1, M2])  # line 16 is the baseline
        self.assertEqual(self.texts(lines[:13] + [between] + lines[16:]),  # without it, line 6 is
                         ["Typed between the two baselines.", M1, M2])

    def test_AH8_position_not_time(self):
        lines = self.lines[:CUT_DELIVERED]
        early = queued_rec("Enqueued before, delivered after.", enqueued="2026-11-09T06:30:00.000Z")
        late = queued_rec("Delivered before the baseline.", enqueued="2026-11-09T07:30:00.000Z")
        self.assertEqual(self.texts(lines[:13] + [late] + lines[13:16] + [early] + lines[16:]),
                         ["Enqueued before, delivered after.", M1, M2])

    def test_AH9_each_occurrence(self):
        lines = self.lines[:CUT_DELIVERED] + [user_rec(M1, promptSource="queued"), user_rec(f" {M1}\n")]
        self.assertEqual(self.texts(lines), [M1, M2, M1, M1])

    def test_AH9b_same_answer_twice_needs_two_quotes(self):
        self.put(self.lines[:CUT_DELIVERED] + [user_rec("yes"), user_rec("yes", ts="2026-11-09T07:05:00.000Z")])
        proc = self.gate(self.with_after(M1, M2, "yes"))
        self.assertFailsWith(proc, '[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn("\n  - 「yes」 (07:05:00Z)\n", proc.stdout)
        self.assertNotIn("(07:00:00Z)", proc.stdout)
        proc = self.gate(self.with_after(M1, M2))
        self.assertFailsWith(proc, "[FAIL] 2 user message(s)", "\n  - 「yes」 (07:00:00Z)\n  - 「yes」 (07:05:00Z)\n")
        self.assertEqual(self.record()["fail_codes"], {"after-handoff": 2})
        self.assertPasses(self.gate(self.with_after(M1, M2, "yes", "yes")))

    def test_AH9c_dialog_answer_and_typed_same_text(self):
        self.put(self.lines[:FULL] + [user_rec(A1)])
        proc = self.gate(self.with_after(M1, M2, A1))
        self.assertFailsWith(proc, '[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn(f"\n  - 「{A1}」 (07:00:00Z)\n", proc.stdout)
        self.assertNotIn("(06:56:30Z)", proc.stdout)
        self.assertPasses(self.gate(self.with_after(M1, M2, A1, A1)))

    def test_AH10b_a_second_copy_of_the_transcript_is_not_judged(self):
        path = self.put(self.lines[:FULL] + [user_rec(A1)])
        proc = self.gate(self.with_after(M1, M2))
        self.assertFailsWith(proc, 'user message(s) after the last /handoff are not in "After Handoff":')
        copy = self.home / ".claude" / "projects" / "zz-copy" / f"{SID}.jsonl"
        copy.parent.mkdir(parents=True)
        copy.write_text(path.read_text(encoding="utf-8").replace(A1, "forged"), encoding="utf-8")
        proc = self.gate(self.with_after(M1, M2))
        self.assertPasses(proc)
        reason = "more than one transcript for the session"
        self.assertEqual(proc.stdout.splitlines()[-3:], [f"WARNING: after-handoff messages not checked: {reason}",
                                                         f"WARNING: reviews not checked: {reason}", STEP_TRANSCRIPT])
        self.assertEqual(2, len(self.mod.transcript_copies(SID, self.home)), "the one counter of copies")

    def test_AH10_degrade(self):
        def warned(proc, reason):
            self.assertPasses(proc)
            last = [f"WARNING: after-handoff messages not checked: {reason}"]
            if reason != "no /handoff input in transcript":  # a transcript-wide reason: the reviews are not checked either
                last.append(f"WARNING: reviews not checked: {reason}")
            last.append(STEP_TRANSCRIPT)
            self.assertEqual(proc.stdout.splitlines()[-len(last):], last)
            self.assertNotIn("Traceback", proc.stderr)
        warned(self.gate(self.text), "transcript not found")
        self.put([self.lines[i] for i in (0, 1, 5, 7, 12)])  # no user record with an origin
        warned(self.gate(self.text), "transcript format unknown")
        self.put(self.lines[:5])
        warned(self.gate(self.text), "no /handoff input in transcript")
        malformed = ['{"type": "user", "origin": "human", "message": {"content": "x"}}',
                     '{"type": "user", "origin": {"kind": "human"}, "message": {"content": ["a string", 3]}}',
                     '{"type": "attachment", "attachment": null}', '{"type": "user", "origin": {"kind": "human"}}',
                     '{"type": "user", "origin": {"kind": "human"}, "message": "a string"}', '["user"]',
                     '{"type": "assistant", "message": {"content": "a string"}}', '{"type": "user", "isMeta": "x"}']
        self.put(self.lines[:16] + malformed + self.lines[16:CUT_DELIVERED])
        proc = self.gate(self.with_after(M1, M2))
        self.assertPasses(proc)
        self.assertNotIn("Traceback", proc.stderr)
        broken = ['{"type": "user", "origin"', "{not json", '"user"', ""]
        self.assertEqual(self.texts(self.lines[:16] + broken + self.lines[16:CUT_DELIVERED]), [M1, M2])
        path = self.put(self.lines[:CUT_DELIVERED])
        with mock.patch.object(self.mod, "classify_record", side_effect=TypeError("boom")):
            self.assertEqual(self.mod.messages_after_handoff(path), ([], "transcript format unknown"))
        with mock.patch.object(self.mod, "TRANSCRIPT_MAX_BYTES", 10):
            self.assertEqual(self.mod.messages_after_handoff(path), ([], "transcript too large"))
        path.unlink()
        path.mkdir()  # found by name, but not a file
        warned(self.gate(self.text), "transcript unreadable")

    def test_AH11_session_header(self):
        self.put(self.lines[:CUT_DELIVERED])
        want = f"**Session:** must be this session's id {SID}"
        for name, text in (("missing", self.text.replace(f"\n**Session:** {SID}", "", 1)),
                           ("other id", self.text.replace(SID, "11111111-1111-4111-8111-111111111111"))):
            with self.subTest(case=name):
                proc = self.gate(self.with_after(M1, M2, text=text))
                self.assertFailsWith(proc, "resume-contract problem(s):", want)
                self.assertEqual(self.record()["fail_codes"], {"contract-session": 1})
        top, prev = "relative/top", "relative/prev"
        broken = self.base.replace("**Toplevel:** /home/u/sample-project", f"**Toplevel:** {top}", 1)
        proc = self.gate(self.with_after(M1, M2, text=broken.replace("**Continues:** none", f"**Continues:** {prev}", 1)))
        order = [f"  - **Toplevel:** is not an absolute path: {top}",
                 f"  - **Continues:** is neither none nor an absolute path: {prev}", f"  - {want}"]
        self.assertEqual([ln for ln in proc.stdout.splitlines() if ln in order], order)  # contract-session is third
        proc = self.gate(self.base, HANDOFF_CALLER="handoff_state.py")
        self.assertPasses(proc)
        self.assertNotIn("Session:", proc.stdout)
        self.assertNotIn("/handoff", proc.stdout)

    def test_AH12_no_env_unchanged(self):
        folder = self.tmp / "base"
        folder.mkdir()
        for name in ("check_handoff.py", "run_log.py"):
            (folder / name).write_bytes((BASE_SNAPSHOTS / GATE_BASE / name).read_bytes())
        self.put(self.lines[:CUT_DELIVERED])  # a transcript that would fail the gate
        def run(script, path, **extra):
            return subprocess.run([sys.executable, str(script), str(path), "--git", "yes"], capture_output=True,
                                  text=True, encoding="utf-8", env=self.env(HANDOFF_LOG="off", **extra))
        for fixture in (VALID, TEMPLATE, PREVIOUS):
            old = run(folder / "check_handoff.py", fixture)
            for name, extra in (("no env", {}), ("not a uuid", {"CLAUDE_CODE_SESSION_ID": "not-a-uuid"}),
                                ("resume caller", {"CLAUDE_CODE_SESSION_ID": SID, "HANDOFF_CALLER": "handoff_state.py"})):
                with self.subTest(fixture=fixture.name, case=name):
                    new = run(CHECKER, fixture, **extra)
                    expected = old.stdout + (STEP_FAILS + "\n" if old.returncode else "")  # hofpart
                    self.assertEqual((new.returncode, new.stdout), (old.returncode, expected))

    def test_AH13_fail_codes_and_privacy(self):
        self.put(self.lines[:CUT_DELIVERED])
        self.gate(self.text)
        self.assertEqual(self.record()["fail_codes"], {"after-handoff": 2})
        self.assertGreaterEqual(self.record()["omitted_lines"], 2)
        raw = (self.tmp / "runs.jsonl").read_text(encoding="utf-8")
        for text in (raw, json.dumps([json.loads(x) for x in raw.splitlines()], ensure_ascii=False)):
            self.assertNotIn(M1[:20], text)
            self.assertNotIn(M2[:10], text)

    def test_AH14_secret(self):
        said = f"Push with {TOKEN} to the demo remote."
        self.put(self.lines[:17] + [user_rec(said)])
        proc = self.gate(self.text)
        self.assertFailsWith(proc, "Push with REDACTED to the demo remote.")
        self.assertNotIn(TOKEN, proc.stdout + proc.stderr)
        self.assertNotIn(TOKEN, (self.tmp / "runs.jsonl").read_text(encoding="utf-8"))
        proc = self.gate(self.with_after(said))
        self.assertFailsWith(proc, "secret-like value (GitHub token)")
        self.assertEqual(self.record()["fail_codes"], {"secret:github-token": 1})
        self.assertNotIn(TOKEN, proc.stdout)
        self.assertPasses(self.gate(self.with_after(said.replace(TOKEN, "REDACTED"))))

    def test_AH15_caps(self):
        long = "word " * 100  # 500 characters
        said = [long] + [f"Message number {n} for the cap test." for n in range(2, 8)]
        self.put(self.lines[:17] + [user_rec(s) for s in said])
        proc = self.gate(self.text)
        self.assertFailsWith(proc, "[FAIL] 7 user message(s) after the last /handoff")
        shown = [ln for ln in proc.stdout.splitlines() if ln.startswith("  - 「")]
        self.assertEqual(len(shown), 5)
        n = " ".join(long.split())
        self.assertEqual(shown[0], "  - 「" + n[:259] + "…" + n[-40:] + "」 (07:00:00Z)")
        self.assertIn("\n  - … and 2 more\n", proc.stdout)
        self.assertEqual(self.record()["fail_codes"], {"after-handoff": 7})

    def test_AH16_codes_and_regex(self):
        self.assertIn("after-handoff", self.mod.FAIL_CODES)
        self.assertIn("contract-session", self.mod.FAIL_CODES)
        spec = importlib.util.spec_from_file_location("run_log_ah16", ROOT / "scripts" / "run_log.py")
        run_log = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_log)
        self.assertEqual(self.mod.SESSION_ID.pattern, run_log.SESSION_ID.pattern)

    def test_AH17_find_transcript(self):
        self.assertIsNone(self.mod.find_transcript("not-a-uuid"))
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertIsNone(self.mod.find_transcript(SID))
            first = self.put(self.lines[:5])
            second = self.home / ".claude" / "projects" / "-tmp-other" / f"{SID}.jsonl"
            second.parent.mkdir(parents=True)
            second.write_text("{}\n", encoding="utf-8", newline="\n")
            os.utime(first, (1_000_000, 1_000_000))
            self.assertEqual(self.mod.find_transcript(SID), second)  # the most recent copy
            os.utime(second, (1_000_000, 1_000_000))
            self.assertEqual(self.mod.find_transcript(SID), first)  # a tie: the first path
            loop = self.home / ".claude" / "projects" / "-tmp-aaa" / f"{SID}.jsonl"
            loop.parent.mkdir(parents=True)
            loop.symlink_to(loop.name)  # a symlink loop: stat() fails on this candidate only
            self.assertEqual(self.mod.find_transcript(SID), first)
            gone = self.home / ".claude" / "projects" / "-tmp-gone" / f"{SID}.jsonl"
            with mock.patch.object(self.mod.Path, "glob", lambda folder, pattern: iter([gone, first])):
                self.assertEqual(self.mod.find_transcript(SID), first)  # a copy gone between glob and stat


# --- A0: failure hints, size limit, next-step dependency markers --------------------------------------
A0_SID = "00000000-0000-4000-8000-0000000000a0"


class FailureHintTest(CheckerCase):
    def item_line(self, proc):
        (line,) = [ln for ln in proc.stdout.splitlines() if ln.startswith("  - [What Has NOT Been Tried Yet]")]
        return line

    def test_BH20_item_missing_labels(self):
        cases = {
            "- Jitter on the backoff — what: spread retries across clients": " (missing: why, how)",
            "- Jitter on the backoff — why: retries stampede after an outage · how: add random(0, delay)": " (missing: what)",
            "- Jitter on the backoff, spread the retries across the clients after an outage": " (missing: what, why, how)",
        }
        for item, suffix in cases.items():
            for extra_env in ({}, {"CLAUDE_CODE_SESSION_ID": A0_SID}):
                with self.subTest(item=item, env=bool(extra_env)):
                    text = set_section(self.base, "What Has NOT Been Tried Yet", item)
                    if extra_env:
                        text = text.replace("**Continues:** none", f"**Continues:** none\n**Session:** {A0_SID}", 1)
                    proc = self.run_text(text, extra_env=extra_env)
                    self.assertFailsWith(proc, "[What Has NOT Been Tried Yet]")
                    self.assertEqual(self.item_line(proc), f"  - [What Has NOT Been Tried Yet] {item}{suffix}")

    def test_BH20_label_hint_follows_the_120_character_cut(self):
        item = "- " + "x" * 150 + " what: a"
        proc = self.run_text(set_section(self.base, "What Has NOT Been Tried Yet", item))
        self.assertEqual(self.item_line(proc), "  - [What Has NOT Been Tried Yet] " + item[:120] + " (missing: why, how)")

    def test_BH20_korean_labels_and_design_path_count(self):
        ok = "- 백오프 지터 — 무엇을: 재시도 분산 · 왜: 장애 뒤 몰림 · how: random(0, delay)"
        self.assertPasses(self.run_text(set_section(self.base, "What Has NOT Been Tried Yet", ok)))
        design = "- Jitter on the backoff, see plans/sync-retry-design.md for the whole proposal"
        self.assertPasses(self.run_text(set_section(self.base, "What Has NOT Been Tried Yet", design)))


class LiveChainMessageTest(CheckerCase):
    def setUp(self):
        super().setUp()
        self.prev = self.tmp / "previous.md"
        self.prev_text = PREVIOUS.read_text(encoding="utf-8")

    def current(self, **state_kw):
        cur = self.base.replace("**Continues:** none", f"**Continues:** {self.prev}")
        return set_section(cur, "Session State", state_section(**state_kw))

    def test_BH21_live_chain_message(self):
        self.prev.write_text(self.prev_text, encoding="utf-8", newline="\n")
        proc = self.run_text(self.current(subagents=live_item(), runners=None))
        self.assertFailsWith(proc, "contract")
        self.assertIn("\n  - Live item full-tests (b7f3e2) from the previous handoff is missing: keep an item with id "
                      "b7f3e2 in a Live field, or list b7f3e2 in a Closed (pointers) keys list\n", proc.stdout)
        self.assertNotIn("(carry it or close it)", proc.stdout)

    def test_BH21_key_is_the_whole_name_without_an_id(self):
        prev = set_section(self.prev_text, "Session State", state_section(
            subagents=live_item(), runners=live_item("full-tests", item_id="b7f3e2"), scheduled=scheduled_item()))
        self.prev.write_text(prev, encoding="utf-8", newline="\n")
        proc = self.run_text(self.current(subagents=live_item(), runners=live_item("full-tests", item_id="b7f3e2")))
        self.assertIn("\n  - Live item nightly-check from the previous handoff is missing: keep an item with id "
                      "nightly-check in a Live field, or list nightly-check in a Closed (pointers) keys list\n", proc.stdout)


class SizeLimitTest(CheckerCase):
    WARNING = re.compile(r"^WARNING: handoff file is (\d+) KiB \(over 24 KiB\)$", re.M)

    def sized(self, size):
        text = self.base.rstrip("\n") + "\n"
        pad = size - len(text.encode("utf-8"))
        self.assertGreater(pad, 0)
        return text + pad_lines(pad)

    def test_BH22_size_limit(self):
        self.assertEqual(load_checker().SIZE_LIMIT_KIB, 24)
        for kib in (20, 24):
            with self.subTest(kib=kib):
                proc = self.run_text(self.sized(kib * 1024))
                self.assertPasses(proc)
                self.assertNotIn("WARNING", proc.stdout)
        proc = self.run_text(self.sized(25 * 1024))
        self.assertPasses(proc)
        self.assertIn("WARNING: handoff file is 25 KiB (over 24 KiB)", proc.stdout.splitlines())
        self.assertEqual(proc.stdout.splitlines()[-2:], ["WARNING: handoff file is 25 KiB (over 24 KiB)", STEP_SIZE])

    def test_BH22_usage_line_is_the_only_docstring_change(self):
        doc = load_checker().__doc__
        self.assertIn("(over 24 KiB)", doc)
        self.assertNotIn("16 KiB", doc)


class NextStepDepsTest(CheckerCase):
    CODE = "contract-next-step-deps"

    def setUp(self):
        super().setUp()
        self.text = self.base.replace("**Continues:** none", f"**Continues:** none\n**Session:** {A0_SID}", 1)

    def check(self, steps, env=True, extra_env=None):
        text = set_section(self.text, "Exact Next Step", steps)
        env_vars = {"CLAUDE_CODE_SESSION_ID": A0_SID} if env else {}
        env_vars.update(extra_env or {})
        return self.run_text(text, extra_env=env_vars)

    def codes(self, steps, **kw):
        proc = self.check(steps, **kw)
        return proc, tail_record(self.tmp / "runs.jsonl")["fail_codes"]

    def test_BH23_no_user_step_passes(self):
        self.assertPasses(self.check("1. Run the tests\n2. Read the first failure\n3. Fix it"))

    def test_BH23_markers_pass(self):
        steps = "1. Prepare the sample\n2. 🔴 사용자: 회귀 실측 계획 승인\n3. 문서 오탈자 정리 (독립)\n4. 승인 뒤 파일럿 실행 (← 2)"
        self.assertPasses(self.check(steps))
        for marker in ("(independent)", "(<- 2)", "(← 1)"):
            with self.subTest(marker=marker):
                self.assertPasses(self.check(f"1. Prepare\n2. 🔴 user: approve the plan\n3. Run the pilot {marker}"))

    def test_BH23_english_and_legacy_markers_pass_and_misspelt_ones_fail(self):
        for marker in ("(independent)", "(Independent)", "(독립)"):
            with self.subTest(marker=marker):
                self.assertPasses(self.check(f"1. 🔴 user: approve\n2. Run the pilot {marker}"))
        for marker in ("(independant)", "(indep)", "independent", "(독 립)"):
            with self.subTest(marker=marker):
                proc, codes = self.codes(f"1. 🔴 user: approve\n2. Run the pilot {marker}")
                self.assertEqual(codes, {self.CODE: 1})

    def test_BH23_missing_marker_fails_with_code_and_message(self):
        proc, codes = self.codes("1. Prepare\n2. 🔴 user: approve the plan\n3. Run the pilot\n4. Tidy docs (independent)")
        self.assertFailsWith(proc, "Exact Next Step step 3 comes after the 🔴 user step 2 and lacks (independent) or (← n)")
        self.assertEqual(codes, {self.CODE: 1})
        self.assertNotIn("step 4", proc.stdout)
        self.assertNotIn("step 1", proc.stdout)

    def test_BH23_every_unmarked_later_step_is_listed(self):
        proc, codes = self.codes("1. 🔴 user: approve\n2. Run the pilot\n3. Tidy docs")
        self.assertEqual(codes, {self.CODE: 2})
        self.assertIn("step 2 comes after the 🔴 user step 1", proc.stdout)
        self.assertIn("step 3 comes after the 🔴 user step 1", proc.stdout)

    def test_BH23_dependency_on_itself_or_a_later_step_fails(self):
        for marker in ("(← 3)", "(← 4)", "(<- 3)"):
            with self.subTest(marker=marker):
                proc, codes = self.codes(f"1. 🔴 user: approve\n2. Prepare (independent)\n3. Run the pilot {marker}\n4. Tidy (independent)")
                self.assertEqual(codes, {self.CODE: 1})

    def test_BH23_bullets_and_indented_lines_are_not_steps(self):
        steps = "1. 🔴 user: approve\n- a bullet with no marker\n   2. an indented sub-step with no marker\n2. Run (← 1)"
        self.assertPasses(self.check(steps))

    def test_BH23_user_step_last_passes(self):
        self.assertPasses(self.check("1. Prepare\n2. Run\n3. 🔴 user: approve the release"))

    def test_BH23_marker_may_sit_on_a_continuation_line(self):
        self.assertPasses(self.check("1. 🔴 user: approve\n2. Run the pilot on the base project\n   first (← 1)"))

    def test_BH23_not_checked_without_the_writing_side(self):
        steps = "1. 🔴 user: approve\n2. Run the pilot"
        self.assertPasses(self.check(steps, env=False))
        self.assertPasses(self.check(steps, extra_env={"CLAUDE_CODE_SESSION_ID": A0_SID, "HANDOFF_CALLER": "handoff_state.py"}))
        plain = set_section(self.base, "Exact Next Step", steps)  # no **Session:** head, no env
        self.assertPasses(self.run_text(plain))

    def test_BH23_code_is_in_the_vocabulary(self):
        self.assertIn(self.CODE, load_checker().FAIL_CODES)


# --- A: Before Handoff and Reviews gates, own-text quote matching -----------------------------------------
FIXTURES = ROOT / "tests" / "fixtures" / "transcript"
BEFORE_SID = "00000000-0000-4000-8000-000000000002"  # before.jsonl
REVIEWS_SID = "00000000-0000-4000-8000-000000000003"  # reviews.jsonl
BEFORE_FULL, REVIEWS_FULL = 15, 14
B1 = "「Plan B」 is the one we keep."  # its quote is short: the whole message is the user's
B2 = "approve plan 2: run the regression pilot on the base project first, then merge."  # after a table-row quote
B3 = "Merge after the pilot"  # a dialog answer
B4 = "what exactly does this condition mean? Explain it, and do the rest as proposed."  # after a pasted quote
B5 = "Keep it fast: no full suite run until the last step."  # after `>` lines, queued
G = "record the pilot decision"  # the /handoff arguments
BEFORE_SHOWN = [f"  - 「{B1}」 (07:00:30Z)", f"  - 「{B2}」 (07:01:00Z)", f"  - 「{B3}」 (07:02:30Z)",
                f"  - 「{B4}」 (07:03:00Z)", f"  - 「{B5}」 (07:04:00Z)", f"  - 「{G}」 (07:05:00Z)"]
BEFORE_HEAD = ('[FAIL] {n} user message(s) before the last /handoff are not in "Before Handoff" '
               "(write - 「…」 → reflected: <section> | unrelated):")
REVIEWS_HEAD = '[FAIL] {n} review run(s) of this session are not in "Reviews" (fill <verdict> and <adopted/rejected>):'
R1 = ("a1111111111111111", "demo-tools:critic")
R2 = ("aplanrev-0123456789abcdef", "demo-tools:code-review")
W1 = ("wf_0123abcd-4e5", "workflow")
R2_SHOWN = "  - aplanrev-0123456789abcdef · demo-tools:code-review · <verdict> · <adopted/rejected>"
SENTINELS = ("regression pilot", "full suite run", "parser check", "parser plan before", "Plan B", "pilot decision")
TS = "2026-11-09T07:00:00.000Z"
HANDOFF_INPUT = "<command-message>handoff</command-message>\n<command-name>/handoff</command-name>"
LONG_QUOTE = "'│ 4 │ report step │ waiting │ - │ 10 min │ - │ user step │'"  # an assistant table row, 40+ characters
OWN_LONG = "ship the report after the pilot, not before."  # 40+ characters: a quote before it is cut
UNREL = ("Go with option B for the parser: keep the old schema, DROP the cache table entirely, and postpone the "
         "migration until the pilot numbers come back next week.")  # 156 characters


def handoff_rec(args=None, ts=TS):
    """A typed /handoff input, with `<command-args>` when args is not None."""
    return user_rec(HANDOFF_INPUT + (f"\n<command-args>{args}</command-args>" if args is not None else ""), ts=ts)


def skill_rec(ts=TS):
    return json.dumps({"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_demo99", "name": "Skill", "input": {"skill": "demo-tools:handoff"}}]}})


def agent_recs(tid, stype, result, ts=TS):
    """An Agent tool_use and its tool_result record carrying `result` as toolUseResult."""
    use = {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": "Agent",
         "input": {"description": "demo", "subagent_type": stype, "prompt": "demo"}}]}}
    res = {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": "Launched."}]}, "toolUseResult": result}
    return [json.dumps(use), json.dumps(res)]


class GateCase(SignalCase):
    sid = BEFORE_SID

    def setUp(self):
        super().setUp()
        self.mod = load_checker()
        self.text = self.base.replace("**Continues:** none", f"**Continues:** none\n**Session:** {self.sid}", 1)

    def put_lines(self, lines, sid=None):
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{sid or self.sid}.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return path

    def fixture_lines(self, name, count=None):
        lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
        return lines if count is None else lines[:count]

    def put_fixture(self, name, count=None, extra=()):
        return self.put_lines(self.fixture_lines(name, count) + list(extra))

    def section(self, name):
        return (FIXTURES / name).read_text(encoding="utf-8")

    def gate(self, text, **extra):
        return self.run_text(text, args=("--git", "yes"), extra_env={"CLAUDE_CODE_SESSION_ID": self.sid, **extra})

    def quoted(self, proc):
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("  - 「")]

    def heads(self, proc):
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("[")]


class BeforeGateTests(GateCase):
    def setUp(self):
        super().setUp()
        self.put_fixture("before.jsonl", BEFORE_FULL)

    def ok_without(self, quote):
        lines = self.section("before_ok.md").split("\n")
        kept = [ln for ln in lines if not ln.startswith(f"- 「{quote}」")]
        self.assertEqual(len(kept), len(lines) - 1)
        return self.text + "\n".join(kept)

    def test_BH1_missing_section_fails(self):
        proc = self.gate(self.text)
        self.assertFailsWith(proc, '[FAIL] 6 user message(s) before the last /handoff are not in "Before Handoff"')
        self.assertEqual(self.heads(proc), [BEFORE_HEAD.format(n=6)])
        self.assertEqual(self.quoted(proc), BEFORE_SHOWN)
        for start in ("「'", "「>", "「<pasted"):
            self.assertNotIn(start, proc.stdout)
        self.assertNotIn("small sample set", proc.stdout)  # the sixth message back is outside the window

    def test_BH2_recorded_passes(self):
        proc = self.gate(self.text + self.section("before_ok.md"))
        self.assertPasses(proc)
        self.assertNotIn("WARNING", proc.stdout)

    def test_BH2b_english_legacy_and_mixed_markers_pass_alike(self):
        legacy = self.section("before_ok.md")
        english = legacy.replace("→ 반영: ", "→ reflected: ").replace("→ 무관", "→ unrelated")
        self.assertNotIn("반영", english)
        self.assertNotIn("무관", english)
        mixed = legacy.replace("→ 무관", "→ unrelated").replace("→ 반영: Exact Next Step", "→ reflected: Exact Next Step")
        after = "\n## After Handoff\n\n- 「unused」 → decision: unchanged\n"
        for name, section in (("english", english), ("legacy", legacy), ("mixed", mixed)):
            with self.subTest(markers=name):
                proc = self.gate(self.text + section + after)
                self.assertPasses(proc)
                self.assertNotIn("WARNING", proc.stdout)
                self.assertEqual(self.record()["before_unrelated"], 1)

    def test_BH3_quote_only_fails(self):
        proc = self.gate(self.text + self.section("before_bypass.md"))
        self.assertFailsWith(proc, BEFORE_HEAD.format(n=3))
        self.assertEqual(self.quoted(proc), [BEFORE_SHOWN[1], BEFORE_SHOWN[3], BEFORE_SHOWN[4]])

    def test_BH3b_verbatim_passes(self):
        self.assertPasses(self.gate(self.text + self.section("before_verbatim.md")))

    def test_BH4_each_incident_alone(self):
        for quote, shown in ((B2, BEFORE_SHOWN[1]), (B5, BEFORE_SHOWN[4]), (B4, BEFORE_SHOWN[3])):
            with self.subTest(quote=quote[:20]):
                proc = self.gate(self.ok_without(quote))
                self.assertFailsWith(proc, BEFORE_HEAD.format(n=1))
                self.assertEqual(self.quoted(proc), [shown])
                self.assertEqual(self.record()["fail_codes"], {"before-handoff": 1})

    def test_BH4b_head_and_tail_of_a_short_message_fail(self):
        lines = self.fixture_lines("before.jsonl", BEFORE_FULL)
        rec = json.loads(lines[4])
        self.assertEqual(rec["message"]["content"], B1)
        rec["message"]["content"] = UNREL
        self.put_lines(lines[:4] + [json.dumps(rec)] + lines[5:])
        ok = self.section("before_ok.md")
        self.assertIn(f"- 「{B1}」 → 무관", ok)
        proc = self.gate(self.text + ok.replace(f"- 「{B1}」", f"- 「{UNREL[:40]}…{UNREL[-40:]}」"))
        self.assertFailsWith(proc, BEFORE_HEAD.format(n=1))
        self.assertEqual(self.quoted(proc), [f"  - 「{UNREL}」 (07:00:30Z)"])
        self.assertPasses(self.gate(self.text + ok.replace(f"- 「{B1}」", f"- 「{UNREL}」")))

    def test_BH8_disposition(self):
        ok = self.section("before_ok.md")
        line = f"- 「{B3}」 → 반영: Exact Next Step"
        self.assertIn(line, ok)
        cases = {"→ 반영: Decisions Made": True, "→ 무관": True, "→ 무관 (잡담)": True,
                 "→ 반영: Decisions": False, "→ 반영: No Such Section": False, "→ 반영: After Handoff": False,
                 "→ 반영: Before Handoff": False, "": False, "→ 결정: x": False, "→ 반영:": False,
                 "→ reflected: Decisions Made": True, "→ reflected: Exact Next Step": True, "→ unrelated": True,
                 "→ unrelated (chat)": True, "→ reflected: Decisions": False, "→ reflected: No Such Section": False,
                 "→ reflected: After Handoff": False, "→ reflected: Before Handoff": False, "→ reflected:": False,
                 "→ reflected Decisions Made": False, "→ recorded: Decisions Made": False, "→ unrelate": False,
                 "→ unrelatedness": False, "→ Unrelated": False, "→ decision: x": False}
        after = "\n## After Handoff\n\n- 「unused」 → decision: unchanged\n"
        for tail, passes in cases.items():
            with self.subTest(tail=tail):
                proc = self.gate(self.text + ok.replace(line, f"- 「{B3}」 {tail}".rstrip()) + after)
                if passes:
                    self.assertPasses(proc)
                else:
                    self.assertFailsWith(proc, BEFORE_HEAD.format(n=1))
                    self.assertEqual(self.quoted(proc), [BEFORE_SHOWN[2]])

    def test_BH11_codes_fields_privacy(self):
        keys = ("after_handoff_lines", "before_handoff_lines", "before_unrelated", "attempt_n", "elapsed_ms",
                "reviews_found", "reviews_recorded")
        self.gate(self.text)
        rec = self.record()
        self.assertEqual(rec["fail_codes"], {"before-handoff": 6})
        self.assertEqual({k: rec[k] for k in keys if k != "elapsed_ms"},
                         {"after_handoff_lines": 0, "before_handoff_lines": 6, "before_unrelated": 0, "attempt_n": 1,
                          "reviews_found": 0, "reviews_recorded": 0})
        self.assertIsInstance(rec["elapsed_ms"], int)
        self.assertGreaterEqual(rec["elapsed_ms"], 0)
        self.assertPasses(self.gate(self.text + self.section("before_ok.md")))
        rec = self.record()
        self.assertEqual((rec["attempt_n"], rec["before_unrelated"], rec["before_handoff_lines"]), (2, 1, 6))
        for extra in ({"CLAUDE_CODE_SESSION_ID": ""}, {"HANDOFF_CALLER": "handoff_state.py"}):
            with self.subTest(extra=extra):
                self.gate(self.text, **extra)
                self.assertEqual({k: self.record()[k] for k in keys}, dict.fromkeys(keys))
        raw = (self.tmp / "runs.jsonl").read_text(encoding="utf-8")
        for sentinel in SENTINELS:
            self.assertNotIn(sentinel, raw)
        self.assertEqual({len(json.loads(x)) for x in raw.splitlines()}, {26})


class OwnTextTests(GateCase):
    def own(self, raw):
        return self.mod.normalize(self.mod.own_text(raw))

    def test_BH5_own_text_table(self):
        long_q, rest = LONG_QUOTE, OWN_LONG
        self.assertGreaterEqual(len(long_q), 40)
        long_c = "「" + "the report step waits for the pilot and one approval" + "」"
        lines = "> The pilot needs about 60 minutes of runner time.\n> Starting it now blocks the merge lane."
        pasted = "' <pasted_content id=\"a1b2\"> step 2 │ parser check │ runs after the schema step │'"
        cases = {
            "' quote 40+ then text": (f"{long_q} {rest}", rest),
            "short ' quote": (f"'ok' {rest}", f"'ok' {rest}"),
            "no closing '": ("'" + long_q[1:-1] + " " + rest, "'" + long_q[1:-1] + " " + rest),
            "' quote only": (long_q, long_q),
            "「 quote 40+ then text": (f"{long_c} {rest}", rest),
            "short 「 quote": (B1, B1),
            "> lines 40+ then text": (f"{lines}\n{rest}", rest),
            "> lines only": (lines, " ".join(lines.split())),
            "short > line": (f"> ok\n{rest}", f"> ok {rest}"),
            "pasted_content start": (f"<pasted_content id=\"x\"> a table {rest}", f"<pasted_content id=\"x\"> a table {rest}"),
            "' pasted ' then text": (f"{pasted} {rest}", rest),
            "plain": (rest, rest),
            "leading space": (f"  \n {long_q}\n{rest}", rest),
            "quote then blank": (f"{long_q}   \n ", long_q),
            "short own text after a quote": (f"{long_q} ship it.", f"{long_q} ship it."),
        }
        for name, (raw, want) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.own(raw), want)

    def test_BH5_boundaries(self):
        rest = OWN_LONG
        q39, q40 = "'" + "x" * 37 + "'", "'" + "x" * 38 + "'"
        folded40 = "'" + "y" * 18 + "\n\n\n" + "y" * 19 + "'"  # 42 characters as typed, 40 once its newlines fold
        folded39 = "'" + "y" * 18 + "\n\n\n" + "y" * 18 + "'"
        long_q = "'" + "z" * 45 + "'"
        mark = "이건 '무관'으로 두고 다음 단계로 넘어가 줘. 테스트는 먼저 돌려서 결과를 확인하고 보고해."
        path = "'/home/demo/projects/sample-app/src/config/settings.py'"
        cases = {
            "39-char quote": (q39 + " rest", q39 + " rest"),
            "39-char quote, long text": (f"{q39} {rest}", f"{q39} {rest}"),
            "40-char quote, short text": (q40 + " rest", q40 + " rest"),
            "40-char quote, long text": (f"{q40} {rest}", rest),
            "40-char own text": (f"{q40} {'w' * 40}", "w" * 40),
            "39-char own text": (f"{q40} {'w' * 39}", f"{q40} {'w' * 39}"),
            "39-char own text over lines": (f"{q40}\n{'w' * 19}\n\n{'w' * 19}", f"{q40} {'w' * 19} {'w' * 19}"),
            "folds to 40": (f"{folded40} {rest}", rest),
            "folds to 39": (f"{folded39} {rest}", self.mod.normalize(f"{folded39} {rest}")),
            "quote closes at the first '": (f"{long_q} {mark}", mark),
            "short text holding quotes": (f"{long_q} 이건 '무관'으로", f"{long_q} 이건 '무관'으로"),
            "a path, then a short order": (f"{path} 이 파일 지워", f"{path} 이 파일 지워"),
        }
        for name, (raw, want) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.own(raw), want)
        self.assertEqual(self.mod.split_quote(f"{path} 이 파일 지워"), (f"{path} 이 파일 지워", False))
        self.assertEqual(self.mod.split_quote(f"{q40} {rest}"), (" " + rest, True))

    def test_BH13_read_marks_stripped_quotes(self):
        said = f"{LONG_QUOTE} {OWN_LONG}"
        path = self.put_lines([user_rec("first one"), handoff_rec(), user_rec(said, ts="2026-11-09T07:01:00.000Z")])
        got = self.mod.read_session(path)
        self.assertEqual(got["after"], [(OWN_LONG, True, "2026-11-09T07:01:00.000Z")])
        self.assertEqual(got["before"], [("first one", False, TS)])
        self.assertEqual(self.mod.messages_after_handoff(path), ([(self.mod.normalize(said), "2026-11-09T07:01:00.000Z")], None))


class MatchRuleTests(GateCase):
    def left(self, msg, section, s=False):
        missing, _ = self.mod.match_quotes([(msg, s, TS)], section)
        return [t for t, _ in missing]

    def test_BH6_match_rule(self):
        self.assertEqual(self.left("ok", "- 「ok」 → decision: unchanged"), [])
        self.assertEqual(self.left("ok", "- 「Ship it after the review」 → decision: keep ok"), ["ok"])
        self.assertEqual(self.left("ok", "- 「ok, maybe」 → decision: unchanged"), ["ok"])
        self.assertEqual(self.left(M1, f"- 「{M1}」 → decision: unchanged"), [])
        self.assertEqual(self.left(M1, f"- 「{M1[:40]}… 」 → decision: unchanged"), [M1])  # the first 40 alone
        self.assertEqual(self.left(M1, f"- 「{M1[:40]}…{M1[-40:]}」 → decision: unchanged"), [M1])  # 300 or less: whole
        self.assertEqual(self.left(UNREL, f"- 「{UNREL[:40]}…{UNREL[-40:]}」 → decision: unchanged"), [UNREL])
        self.assertEqual(self.left(M1, "- 「another line」 → decision: " + M1), [M1])  # the last 40 need the closing 」
        respaced = "- 「Move part C to the\n  second   round and\tship A and B first.」 → decision: defer C"
        self.assertEqual(self.left(M1, respaced), [])
        long = " ".join(f"word{i}" for i in range(80))
        self.assertGreater(len(long), 500)
        shown = self.mod.shown_quotes([(long, TS)])[0]
        self.assertEqual(shown, "「" + long[:259] + "…" + long[-40:] + "」 (07:00:00Z)")
        self.assertEqual(self.left(long, f"- {shown.rsplit(' (', 1)[0]} → decision: unchanged"), [])
        self.assertEqual(self.left(long, f"- 「{long[:300]}…」 → decision: unchanged"), [long])  # the -3 cut
        self.assertEqual(self.left(long, f"- 「…{long[-40:]}」 → decision: unchanged"), [long])  # the last 40 alone
        self.assertEqual(self.left(long, f"- 「{long[:259]}…{long[-40:]} more」 → decision: unchanged"), [long])  # 」 right after
        self.assertEqual(self.left(long, f"- 「{long[:258]}…{long[-40:]}」 → decision: unchanged"), [long])
        self.assertEqual(self.left(long, f"- 「{long[:259]}」 → decision: {long[-40:]}」"), [])  # one item holds both
        self.assertEqual(self.left(long, f"- 「{long[:259]}」 → decision: x\n- 「{long[-40:]}」 → decision: x"), [long])
        self.assertEqual(self.left(M2, f"- 「{unicodedata.normalize('NFD', M2)}」 → decision: unchanged"), [])
        twice = [("yes", False, TS), ("yes", False, "2026-11-09T07:05:00.000Z")]
        self.assertEqual(self.mod.match_quotes(twice, "- 「yes」 → decision: x")[0], [("yes", "2026-11-09T07:05:00.000Z")])
        self.assertEqual(self.mod.match_quotes(twice, "- 「yes」 → decision: x\n- 「yes」 → decision: y")[0], [])

    def test_BH6_length_boundaries(self):
        def sized(n):
            return ("word " * 80)[:n - 1] + "x"
        for n in (299, 300):
            with self.subTest(n=n):
                m = sized(n)
                self.assertEqual(len(m), n)
                self.assertEqual(self.left(m, f"- 「{m[:259]}…{m[-40:]}」 → decision: x"), [m])
                self.assertEqual(self.left(m, f"- 「{m}」 → decision: x"), [])
        m = sized(301)
        self.assertEqual(self.left(m, f"- 「{m[:259]}…{m[-40:]}」 → decision: x"), [])
        self.assertEqual(self.left(m, f"- 「{m[:259]}…{m[-39:]}」 → decision: x"), [m])
        for n in (39, 40):
            with self.subTest(n=n):
                m = sized(n)
                self.assertEqual(self.left(m, f"- 「{m}」 → decision: x"), [])
                self.assertEqual(self.left(m, f"- 「another line」 → decision: 「{m}」"), [] if n == 40 else [m])

    def test_BH6_shown_line_round_trip(self):
        texts = [("word " * 130)[:n - 1] + "x" for n in (1, 39, 40, 41, 156, 259, 299, 300, 301, 302, 640)]
        texts += [UNREL, M2, "use 「A」 then 「B」 → done, and keep the old report format for the pilot",
                  "Do these: - step one of the plan with enough words - step two of the plan with enough words"]
        titles = {"Decisions Made"}
        for text in texts:
            for cut in ((False, True) if len(text) >= 40 else (False,)):
                with self.subTest(n=len(text), cut=cut):
                    line = self.mod.quote_line(text, TS)
                    self.assertEqual(self.mod.match_quotes([(text, cut, TS)], f"- {line} → reflected: Decisions Made",
                                                           titles), ([], 0))
                    bare = line.rsplit(" (", 1)[0]
                    self.assertEqual(self.left(text, f"- {bare} → decision: unchanged", s=cut), [])

    def test_BH6_stripped_quote_own_text(self):
        n = OWN_LONG
        self.assertEqual(self.left(n, f"- 「{n}」 → decision: x", s=True), [])
        self.assertEqual(self.left(n, f"- 「{LONG_QUOTE} {n}」 → decision: x", s=True), [])  # the quote along
        self.assertEqual(self.left(n, f"- 「…{n}」 → decision: x", s=True), [])
        self.assertEqual(self.left(n, f"- 「…{n}」 → decision: x", s=False), [n])
        self.assertEqual(self.left(n, f"- 「{n[:40]}…{n[-40:]}」 → decision: x", s=True), [n])
        self.assertEqual(self.left(n, f"- 「{n[1:]}」 → decision: x", s=True), [n])

    def test_BH6_multiline_message_needs_the_shown_line(self):
        raw = "Do these:\n- step one of the plan with enough words\n- step two of the plan with enough words"
        n = self.mod.normalize(raw)
        self.assertEqual(self.left(n, f"- 「{raw}」 → decision: unchanged"), [n])  # its list lines split the item
        self.assertEqual(self.left(n, f"- 「{n}」 → decision: unchanged"), [])

    def test_BH6_moved_after_cases(self):
        twins = [(M1 + " Then C.", False, TS), (M1 + " Then D.", False, "2026-11-09T07:01:00.000Z")]
        missing, _ = self.mod.match_quotes(twins, f"- 「{M1}」 → decision: unchanged")
        self.assertEqual([t for t, _ in missing], [M1 + " Then C.", M1 + " Then D."])
        both = "".join(f"- 「{t}」 → decision: unchanged\n" for t, _, _ in twins)
        self.assertEqual(self.mod.match_quotes(twins, both)[0], [])
        self.assertEqual(self.left("A", "- 「「A」안은 버리고 「B」안으로 가자.」 → decision: plan B"), ["A"])
        self.assertEqual(self.left("A", "  - 「A」 → decision: unchanged"), [])  # an indented item still opens one

    def test_BH6_short_own_text_keeps_the_quote(self):
        said = f"{LONG_QUOTE} keep it"
        got = self.mod.read_session(self.put_lines([user_rec("first one"), handoff_rec(), user_rec(said)]))
        whole = self.mod.normalize(said)
        self.assertEqual(got["after"], [(whole, False, TS)])
        self.assertEqual(self.mod.match_quotes(got["after"], f"- 「{said}」 → decision: x")[0], [])
        self.assertEqual(self.mod.match_quotes(got["after"], "- 「keep it」 → decision: x")[0], [(whole, TS)])
        self.assertEqual(self.mod.match_quotes(got["after"], f"- 「…{LONG_QUOTE[-30:]} keep it」 → decision: x")[0],
                         [(whole, TS)])
        path = "'/home/demo/projects/sample-app/src/config/settings.py' 이 파일 지워"
        got = self.mod.read_session(self.put_lines([user_rec("first one"), handoff_rec(), user_rec(path)]))
        self.assertEqual(got["after"], [(path, False, TS)])
        self.assertEqual(self.mod.match_quotes(got["after"], "- 「이 파일 지워」 → decision: x")[0], [(path, TS)])
        self.assertEqual(self.mod.match_quotes(got["after"], f"- 「{path}」 → decision: x")[0], [])


class WindowTests(GateCase):
    def read(self, lines):
        got = self.mod.read_session(self.put_lines(lines))
        self.assertIsNone(got["msg_reason"])
        return got

    def texts(self, lines, key="before"):
        return [t for t, _, _ in self.read(lines)[key]]

    def test_BH7_window(self):
        msgs = [user_rec(f"message {i}") for i in range(1, 8)]
        self.assertEqual(self.texts(msgs + [handoff_rec()]), [f"message {i}" for i in range(3, 8)])
        self.assertEqual(self.texts(msgs[:4] + [handoff_rec()] + msgs[4:] + [handoff_rec()]),
                         [f"message {i}" for i in range(3, 8)])  # the window runs past the earlier /handoff
        self.assertEqual(self.texts(msgs[:2] + [handoff_rec()]), ["message 1", "message 2"])
        self.assertEqual(self.texts(msgs[:2] + [handoff_rec(), user_rec("late")], key="after"), ["late"])
        self.assertEqual(self.texts(msgs[:1] + [handoff_rec("  keep  the\nplan ")], key="args"), ["keep the plan"])
        self.assertEqual(self.read(msgs[:1] + [handoff_rec("keep the plan")])["args"], [("keep the plan", False, TS)])
        for name, last in (("no args", handoff_rec()), ("empty args", handoff_rec("")), ("blank args", handoff_rec("  "))):
            with self.subTest(case=name):
                self.assertEqual(self.read(msgs[:1] + [handoff_rec("earlier"), last])["args"], [])
        # r4 M: a Skill call right after a typed /handoff is the same input (the link command), its arguments stay
        self.assertEqual(self.read(msgs[:1] + [handoff_rec("earlier"), skill_rec()])["args"], [("earlier", False, TS)])
        self.assertEqual(self.read(msgs[:1] + [handoff_rec("earlier"), user_rec("said"), skill_rec()])["args"], [])
        noise = [user_rec("meta", isMeta=True), user_rec("system", promptSource="system"),
                 user_rec("peer", origin={"kind": "peer"}), user_rec("no origin", origin=None),
                 queued_rec("<task-notification>x</task-notification>", kind="task-notification")]
        self.assertEqual(self.texts(msgs[:1] + noise + [handoff_rec()]), ["message 1"])

    def test_BH7_baseline_time(self):
        got = self.read([user_rec("one"), handoff_rec(ts="2026-11-09T07:09:00.000Z")])
        self.assertEqual(got["baseline_ts"], "2026-11-09T07:09:00.000Z")


def named_handoff_rec(name, args=None, ts=TS):
    """A typed handoff input recorded under the command name `name`, with `<command-args>` when args is not None."""
    text = f"<command-message>{name[1:]}</command-message>\n<command-name>{name}</command-name>"
    return user_rec(text + (f"\n<command-args>{args}</command-args>" if args is not None else ""), ts=ts)


class NamespacedHandoffTests(GateCase):
    """A /handoff typed under the plugin name (`/devenv:handoff`) is the same baseline as `/handoff`; a handoff
    command of another namespace is not."""
    LATE = "2026-11-09T07:09:00.000Z"

    def session(self, name, args="keep the plan"):
        lines = [user_rec("one"), user_rec("two"), named_handoff_rec(name, args, ts=self.LATE), user_rec("late")]
        got = self.mod.read_session(self.put_lines(lines))
        return {key: got[key] for key in ("after", "before", "args", "baseline_ts", "msg_reason")}

    def test_plugin_name_is_the_manifest_name(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(self.mod.PLUGIN_NAME, manifest["name"])

    def test_plugin_form_gives_the_same_baseline_and_arguments(self):
        plain = self.session("/handoff")
        self.assertEqual(plain["args"], [("keep the plan", False, self.LATE)])
        self.assertEqual([t for t, _, _ in plain["before"]], ["one", "two"])
        self.assertEqual([t for t, _, _ in plain["after"]], ["late"])
        self.assertEqual(self.session(f"/{self.mod.PLUGIN_NAME}:handoff"), plain)
        rec = json.loads(named_handoff_rec(f"/{self.mod.PLUGIN_NAME}:handoff", "keep it"))
        self.assertEqual(self.mod.classify_record(rec), "baseline")
        self.assertEqual(self.mod.handoff_args(rec), ["keep it"])

    def test_other_namespace_and_near_names_are_not_a_handoff_input(self):
        for name in ("/demo-kit:handoff", f"/{self.mod.PLUGIN_NAME}:resume-handoff",
                     f"/{self.mod.PLUGIN_NAME}:handoff-notes", "/handoff-notes"):
            with self.subTest(name=name):
                rec = json.loads(named_handoff_rec(name, "keep it"))
                self.assertIsNone(self.mod.classify_record(rec))
                self.assertEqual(self.mod.handoff_args(rec), [])
                self.assertEqual(self.session(name)["msg_reason"], "no /handoff input in transcript")
        lines = [user_rec("one"), handoff_rec("real args"), user_rec("two"), named_handoff_rec("/demo-kit:handoff", "x"),
                 user_rec("three")]
        got = self.mod.read_session(self.put_lines(lines))
        self.assertEqual([t for t, _, _ in got["after"]], ["two", "three"])
        self.assertEqual([t for t, _, _ in got["args"]], ["real args"])


class AfterQuoteTests(GateCase):
    sid = SID

    def with_after(self, *quotes):
        body = "".join(f"- 「{q}」 → decision: unchanged\n" for q in quotes)
        return self.text + f"\n## Before Handoff\n\n- 「{BEFORE_1}」 → unrelated\n\n## After Handoff\n\n{body}"

    def test_BH9_after_gate_quote_strip(self):
        own = "ship the report after the pilot, not before."
        self.put_lines(TRANSCRIPT.read_text(encoding="utf-8").splitlines()[:FULL] + [user_rec(f"{LONG_QUOTE} {own}")])
        proc = self.gate(self.with_after(M1, M2, A1, LONG_QUOTE))  # the quote alone opened the -3 needle
        self.assertFailsWith(proc, '[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":')
        self.assertIn(f"\n  - 「{own}」 (07:00:00Z)\n", proc.stdout)
        self.assertEqual(self.record()["fail_codes"], {"after-handoff": 1})
        self.assertPasses(self.gate(self.with_after(M1, M2, A1, own)))
        self.assertPasses(self.gate(self.with_after(M1, M2, A1, f"{LONG_QUOTE} {own}")))


class AttemptPathTests(GateCase):
    def run_in(self, cwd, arg, **extra):
        return subprocess.run([sys.executable, str(CHECKER), arg, "--git", "yes"], cwd=cwd, capture_output=True,
                              text=True, encoding="utf-8", env=self.env(CLAUDE_CODE_SESSION_ID=self.sid, **extra))

    def test_BH61b_relative_path_is_recorded_absolute(self):
        (self.tmp / "handoff.md").write_text(self.text, encoding="utf-8", newline="\n")
        other = self.tmp / "elsewhere"
        other.mkdir()
        (other / "handoff.md").write_text(self.text, encoding="utf-8", newline="\n")
        self.run_in(self.tmp, "handoff.md")
        real = self.tmp.resolve()  # the cwd a process sees
        self.assertEqual((self.record()["handoff"], self.record()["attempt_n"]), (str(real / "handoff.md"), 1))
        self.run_in(other, "handoff.md")  # the same name in another folder is another file
        self.assertEqual((self.record()["handoff"], self.record()["attempt_n"]), (str(real / "elsewhere/handoff.md"), 1))
        self.run_in(other, str(real / "handoff.md"))
        self.assertEqual(self.record()["attempt_n"], 2)

    def test_BH61b_unknown_user_keeps_the_record(self):
        arg = "~nosuchuser-bh61/handoff.md"  # main() stops at the path (exit 2, as in 2026.11.09-3); the record stays
        proc = self.run_in(self.tmp, arg)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("run log not written", proc.stderr)
        rec = self.record()
        self.assertEqual((rec["handoff"], rec["fail_codes"]), (str(self.tmp.resolve() / arg), {"internal": 1}))


class DegradeTests(GateCase):
    def test_BH10_no_transcript(self):
        proc = self.gate(self.text)
        self.assertPasses(proc)
        self.assertEqual(proc.stdout.splitlines()[-3:], ["WARNING: after-handoff messages not checked: transcript not found",
                                                         "WARNING: reviews not checked: transcript not found",
                                                         STEP_TRANSCRIPT])
        self.assertNotIn("before the last /handoff", proc.stdout)
        self.assertNotIn("review run(s)", proc.stdout)

    def test_BH10_malformed_records(self):
        bad = ['{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Agent", "input": "x"}]}}',
               '{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Agent", "id": "t9", '
               '"input": {"subagent_type": 3}}]}}',
               '{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Agent", "id": ["t8"], '
               '"input": {"subagent_type": "demo-tools:critic"}}]}}',
               '{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Workflow", "id": "t7"}]}}',
               '{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t7"}]}, '
               '"toolUseResult": {"runId": 5}}',
               '{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": ["t8"]}]}, '
               '"toolUseResult": {"agentId": "a1"}}',
               '{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t9"}]}, '
               '"toolUseResult": ["a list"]}',
               '{"type": "user", "message": {"content": [{"type": "tool_result"}, "text", 3]}, "toolUseResult": null}',
               '{"type": "user", "origin": {"kind": "human"}, "message": {"content": "<command-name>/handoff</command-name>'
               '<command-args>"}, "isMeta": true}',
               "{not json", '["assistant"]', '"user"']
        lines = self.fixture_lines("before.jsonl", BEFORE_FULL)
        self.put_lines(lines[:4] + bad + lines[4:])
        proc = self.gate(self.text + self.section("before_ok.md"))
        self.assertPasses(proc)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual([ln for ln in proc.stdout.splitlines() if "WARNING" in ln],
                         ["WARNING: reviews not checked: runId missing from a Workflow result"])  # t7's runId is 5
        self.assertEqual(self.mod.read_session(self.put_lines(lines[:4] + bad))["reviews"], [])

    def test_BH10_no_baseline_still_checks_reviews(self):
        self.sid = REVIEWS_SID
        self.text = self.text.replace(BEFORE_SID, REVIEWS_SID)
        self.put_fixture("reviews.jsonl", REVIEWS_FULL - 1)
        proc = self.gate(self.text + self.section("reviews_missing.md"))
        self.assertFailsWith(proc, REVIEWS_HEAD.format(n=1))
        self.assertEqual(proc.stdout.splitlines()[-3:],
                         ["WARNING: after-handoff messages not checked: no /handoff input in transcript",
                          STEP_TRANSCRIPT, STEP_GATES])
        self.assertNotIn("reviews not checked", proc.stdout)
        self.assertNotIn("before the last /handoff", proc.stdout)

    def test_BH10_reader_reasons(self):
        path = self.put_fixture("reviews.jsonl", REVIEWS_FULL)
        self.assertEqual(self.mod.read_session(None)["msg_reason"], "transcript not found")
        self.assertEqual(self.mod.read_session(None)["review_reason"], "transcript not found")
        with mock.patch.object(self.mod, "TRANSCRIPT_MAX_BYTES", 10):
            got = self.mod.read_session(path)
            self.assertEqual((got["msg_reason"], got["review_reason"]), ("transcript too large",) * 2)
        with mock.patch.object(self.mod, "classify_record", side_effect=TypeError("boom")):
            got = self.mod.read_session(path)
            self.assertEqual((got["msg_reason"], got["review_reason"]), ("transcript format unknown",) * 2)
            self.assertEqual((got["after"], got["before"], got["args"], got["reviews"]), ([], [], [], []))
        lines = self.fixture_lines("reviews.jsonl", REVIEWS_FULL)
        got = self.mod.read_session(self.put_lines([ln.replace('"origin"', '"source"') for ln in lines]))
        self.assertEqual((got["msg_reason"], got["review_reason"]), ("transcript format unknown",) * 2)

    def test_BH10_no_env_matches_base_commit(self):
        folder = self.tmp / "base"
        folder.mkdir()
        for name in ("check_handoff.py", "run_log.py"):
            (folder / name).write_bytes((BASE_SNAPSHOTS / BASE_COMMIT[:7] / name).read_bytes())
        self.put_fixture("before.jsonl", BEFORE_FULL)
        for fixture in (VALID, TEMPLATE, PREVIOUS):
            with self.subTest(fixture=fixture.name):
                old, new = (subprocess.run([sys.executable, str(script), str(fixture), "--git", "yes"],
                                           capture_output=True, text=True, encoding="utf-8",
                                           env=self.env(HANDOFF_LOG="off")) for script in (folder / "check_handoff.py", CHECKER))
                expected = old.stdout + (STEP_FAILS + "\n" if old.returncode else "")  # hofpart
                self.assertEqual((new.returncode, new.stdout), (old.returncode, expected))


class OutputOrderTests(GateCase):
    sid = REVIEWS_SID

    def test_BH12_output_order(self):
        self.put_fixture("reviews.jsonl", REVIEWS_FULL, [user_rec("Ship the parser fix after the merge.",
                                                                  ts="2026-11-09T08:10:00.000Z")])
        text = set_section(self.text, "Environment & Setup Notes", f"Use {TOKEN} here", sep=False)
        proc = self.gate(text)
        heads = self.heads(proc)
        self.assertTrue(heads[0].startswith("[FAIL] 1 secret-like value(s)"), proc.stdout)
        self.assertEqual(heads[1:], ['[FAIL] 1 user message(s) after the last /handoff are not in "After Handoff":',
                                     BEFORE_HEAD.format(n=1), REVIEWS_HEAD.format(n=3)])
        self.assertEqual(self.record()["fail_codes"],
                         {"secret:github-token": 1, "after-handoff": 1, "before-handoff": 1, "reviews": 3})
        (self.home / ".claude" / "projects" / "-tmp-demo" / f"{self.sid}.jsonl").unlink()
        big = self.text.rstrip("\n") + "\n" + pad_lines(25 * 1024 + 1)
        proc = self.gate(big)
        self.assertPasses(proc)
        out = proc.stdout.splitlines()
        self.assertTrue(out[0].startswith("[PASS]"), proc.stdout)
        self.assertEqual(out[1:], [f"WARNING: handoff file is {-(-len(big.encode('utf-8')) // 1024)} KiB (over 24 KiB)",
                                   "WARNING: after-handoff messages not checked: transcript not found",
                                   "WARNING: reviews not checked: transcript not found", STEP_SIZE, STEP_TRANSCRIPT])


class InterfaceTests(GateCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.old = base_checker_module(cls)

    def test_BH13_vocab_and_interface(self):
        for code in ("before-handoff", "reviews", "contract-next-step-deps"):
            self.assertIn(code, self.mod.FAIL_CODES)
        for name in ("classify_record", "messages_after_handoff", "unrecorded", "shown_quotes", "after_handoff_check",
                     "find_transcript"):
            with self.subTest(name=name):
                self.assertEqual(str(inspect.signature(getattr(self.mod, name))),
                                 str(inspect.signature(getattr(self.old, name))))
        self.assertEqual(self.mod.TRANSCRIPT_MAX_BYTES, self.old.TRANSCRIPT_MAX_BYTES)
        cases = [([("ok", TS)], "- 「ok」 → decision: unchanged"), ([("ok", TS)], "- 「Ship it after the review」 → decision: keep ok"),
                 ([("A", TS)], "  - 「A」 → decision: unchanged"), ([(M1, TS)], f"- 「{M1[:40]}… 」 → decision: unchanged"),
                 ([(M1 + " Then C.", TS), (M1 + " Then D.", TS)], f"- 「{M1}」 → decision: unchanged")]
        for msgs, section in cases:
            with self.subTest(section=section[:30]):
                self.assertEqual(self.mod.unrecorded(msgs, section), self.old.unrecorded(msgs, section))
        self.assertEqual(self.mod.unrecorded([("ok", TS)], "- 「ok」 → decision: unchanged"), [])
        said = f"{LONG_QUOTE} {OWN_LONG}"
        path = self.put_lines([user_rec("first one"), handoff_rec(), user_rec(said)])
        self.assertEqual(self.mod.messages_after_handoff(path), self.old.messages_after_handoff(path))
        self.assertEqual(self.mod.read_session(path)["after"], [(OWN_LONG, True, TS)])
        before = self.put_lines(self.fixture_lines("before.jsonl", BEFORE_FULL) + [user_rec(said)])
        self.assertEqual(self.mod.messages_after_handoff(before), self.old.messages_after_handoff(before))


class ReviewsGateTests(GateCase):
    sid = REVIEWS_SID

    def setUp(self):
        super().setUp()
        self.put_fixture("reviews.jsonl", REVIEWS_FULL)

    def test_BH14_reviews_gate(self):
        missing = self.text + self.section("reviews_missing.md")
        proc = self.gate(missing)
        self.assertFailsWith(proc, REVIEWS_HEAD.format(n=1))
        self.assertEqual([ln for ln in proc.stdout.splitlines() if ln.startswith("  - a")], [R2_SHOWN])
        self.assertEqual(self.record()["fail_codes"], {"reviews": 1})
        self.assertEqual((self.record()["reviews_found"], self.record()["reviews_recorded"]), (3, 2))
        pasted = missing.replace("## Reviews\n\n", "## Reviews\n\n" + R2_SHOWN[2:] + "\n", 1)
        self.assertIn(R2_SHOWN[2:], pasted)
        self.assertFailsWith(self.gate(pasted), REVIEWS_HEAD.format(n=1))  # the shown line leaves two cells to fill
        self.assertPasses(self.gate(self.text + self.section("reviews_ok.md")))
        self.assertEqual((self.record()["reviews_found"], self.record()["reviews_recorded"]), (3, 3))
        self.assertEqual(self.record()["before_handoff_lines"], 1)
        raw = (self.tmp / "runs.jsonl").read_text(encoding="utf-8")
        # cell text only: the printed placeholder <adopted/rejected> is the checker's own wording
        for sentinel in SENTINELS + ("adopted the", "adopted both", "retry cap", "cache rewrite"):
            self.assertNotIn(sentinel, raw)

    def test_BH14b_run_id_missing_warns(self):
        lines = self.fixture_lines("reviews.jsonl", REVIEWS_FULL)
        flow = [json.loads(ln) for ln in agent_recs("toolu_demo31", "demo-tools:critic", {"status": "async_launched"})]
        flow[0]["message"]["content"][0].update(name="Workflow", input={"script": "demo"})
        cases = {"agent": (agent_recs("toolu_demo30", "demo-tools:critic", {"status": "async_launched"}),
                           "agentId missing from an Agent result"),
                 "workflow": ([json.dumps(rec) for rec in flow], "runId missing from a Workflow result")}
        for name, (extra, reason) in cases.items():
            with self.subTest(case=name):
                self.put_lines(lines[:-1] + extra + lines[-1:])
                proc = self.gate(self.text + self.section("reviews_ok.md"))
                self.assertPasses(proc)
                self.assertEqual(proc.stdout.splitlines()[-2:], [f"WARNING: reviews not checked: {reason}", STEP_TRANSCRIPT])
                self.assertEqual((self.record()["reviews_found"], self.record()["reviews_recorded"]), (3, 3))
                proc = self.gate(self.text + self.section("reviews_missing.md"))
                self.assertFailsWith(proc, REVIEWS_HEAD.format(n=1))
                self.assertEqual(proc.stdout.splitlines()[-3:],
                                 [f"WARNING: reviews not checked: {reason}", STEP_TRANSCRIPT, STEP_GATES])
        self.put_lines(lines[:-1] + agent_recs("toolu_demo32", "demo-tools:builder", {"status": "async_launched"})
                       + agent_recs("toolu_demo33", "demo-tools:critic", "Error: could not start") + lines[-1:])
        self.assertNotIn("WARNING", self.gate(self.text + self.section("reviews_ok.md")).stdout)

    def test_BH15_review_type_table(self):
        is_review = self.mod.is_review_type
        for stype in ("demo-tools:critic", "demo-tools:architect", "demo-tools:code-review", "verifier", "peer-judge",
                      "x:Reviewer", "demo-tools:doc-reviewer", "a:b:critic"):
            with self.subTest(stype=stype):
                self.assertTrue(is_review(stype))
        for stype in ("demo-tools:builder", "explore", "planner", "general", "review:builder", "architects", None, 3, ""):
            with self.subTest(stype=stype):
                self.assertFalse(is_review(stype))
        lines = self.fixture_lines("reviews.jsonl", REVIEWS_FULL)
        self.assertEqual(self.mod.read_session(self.put_lines(lines))["reviews"], [R1, R2, W1])
        without_rounds = lines[:5] + lines[7:]  # no SendMessage round
        self.assertEqual(self.mod.read_session(self.put_lines(without_rounds))["reviews"], [R1, R2, W1])
        without_reuse = lines[:7] + lines[9:]  # no builder reusing the reviewer's name
        self.assertEqual(self.mod.read_session(self.put_lines(without_reuse))["reviews"], [R1, R2, W1])
        twice = lines + agent_recs("toolu_demo20", "demo-tools:critic", {"status": "async_launched", "agentId": R1[0]})
        self.assertEqual(self.mod.read_session(self.put_lines(twice))["reviews"], [R1, R2, W1])  # an id once
        failed = lines[:11] + agent_recs("toolu_demo21", "demo-tools:verifier", "Error: could not start")
        self.assertEqual(self.mod.read_session(self.put_lines(failed))["reviews"], [R1, R2, W1])
        no_baseline = self.mod.read_session(self.put_lines(lines[:-1]))
        self.assertEqual((no_baseline["reviews"], no_baseline["review_reason"]), ([R1, R2, W1], None))

    def test_BH16_reviews_row_match(self):
        left = self.mod.unrecorded_reviews
        rid = R2[0]
        cases = {
            f"- {rid} · demo-tools:code-review · approve · adopted the cap": True,
            f"- {rid} · demo-tools:code-review · running · not returned yet": True,
            f"- {rid} · demo-tools:code-review · approve · adopted · and a note": True,
            f"- {rid} · demo-tools:code-review\n  · approve · adopted the cap": True,
            f"- {rid} · demo-tools:code-review · approve": False,
            f"- {rid} · demo-tools:code-review · <verdict> · adopted": False,
            f"- {rid} · demo-tools:code-review · TBD · adopted": False,
            f"- {rid} · demo-tools:code-review ·  · adopted": False,
            f"- {rid} · demo-tools:code-review · approve · [채택/기각]": False,
            f"- {rid} · demo-tools:code-review · approve · <채택/기각>": False,
            f"- {rid} · demo-tools:code-review · approve · <adopted/rejected>": False,
            f"- {rid} · demo-tools:code-review · approve · [adopted/rejected]": False,
            f"- {rid} · demo-tools:code-review · approve · rejected: out of scope": True,
            f"- note on {rid} · demo-tools:code-review · approve · adopted": False,
            f"- {rid}0 · demo-tools:code-review · approve · adopted": False,
            f"- {rid[:-1]} · demo-tools:code-review · approve · adopted": False,
            f"* {rid} · demo-tools:code-review · approve · adopted": False,
        }
        for row, recorded in cases.items():
            with self.subTest(row=row):
                self.assertEqual(left([R2], row), [] if recorded else [R2])
        self.assertEqual(left([R1, R2, W1], self.section("reviews_ok.md").split("## Before Handoff")[0]), [])


# --- M4: work after the last /handoff (returns, dispatches, writes, runners, schedules) ---------------------
WORK_SID = "00000000-0000-4000-8000-000000000004"
WORK_TS = "2026-11-12T13:40:00.000Z"
WORK_HEAD = '[FAIL] {n} work item(s) after the last /handoff are not in "Work After Handoff"'


def w_use(tid, tool, given, ts=WORK_TS):
    """An assistant record holding one tool_use."""
    return json.dumps({"type": "assistant", "timestamp": ts, "cwd": "/work/p", "sessionId": WORK_SID, "message": {
        "role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": tool, "input": given}]}})


def w_result(tid, result, ts=WORK_TS):
    """The user record carrying a tool's result, `result` as toolUseResult."""
    return json.dumps({"type": "user", "timestamp": ts, "sessionId": WORK_SID, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}, "toolUseResult": result})


def w_notice(task_id, ts=WORK_TS, queued=False):
    """A background task notification, as a user record or as a queued_command attachment."""
    text = (f"<task-notification>\n<task-id>{task_id}</task-id>\n<tool-use-id>toolu_x</tool-use-id>\n"
            "<status>completed</status>\n</task-notification>")
    origin = {"kind": "task-notification", "producer": "session-task"}
    if queued:
        return json.dumps({"type": "attachment", "timestamp": ts, "sessionId": WORK_SID, "attachment": {
            "type": "queued_command", "prompt": text, "commandMode": "task-notification", "origin": origin,
            "timestamp": ts}})
    return json.dumps({"type": "user", "timestamp": ts, "sessionId": WORK_SID, "origin": origin,
                       "message": {"role": "user", "content": text}})


def w_teammate(name, body, ts=WORK_TS):
    """A message from a teammate lane, as the harness delivers it (no origin)."""
    text = (f'Another Claude session sent a message:\n<teammate-message teammate_id="{name}" color="red">\n{body}\n'
            "</teammate-message>")
    return json.dumps({"type": "user", "timestamp": ts, "sessionId": WORK_SID,
                       "message": {"role": "user", "content": text}})


def w_idle(name, result="DONE: the diff is ready"):
    body = {"type": "idle_notification", "from": name, "timestamp": WORK_TS, "idleReason": "available"}
    if result is not None:
        body["result"] = result
    return json.dumps(body, separators=(",", ":"))


def w_skill(ts="2026-11-12T13:39:00.000Z"):
    """The /handoff input as a Skill call."""
    return w_use("toolu_handoff", "Skill", {"skill": "devenv:handoff"}, ts=ts)


class WorkAfterHandoffTests(GateCase):
    """M4-a (m4-after-handoff-plan.md section 3): work after the last /handoff input counts until a Live field or
    an item of `## Work After Handoff` names its key."""
    sid = WORK_SID

    def setUp(self):
        super().setUp()
        self.handoff = self.home / ".claude" / "handoffs" / "2026-11-12-work-session.tmp"
        self.handoff.parent.mkdir(parents=True)
        self.start = [user_rec("do the work", ts="2026-11-12T13:38:00.000Z", sessionId=WORK_SID), w_skill(),
                      w_use("toolu_hw", "Write", {"file_path": str(self.handoff), "content": "x"}),
                      w_result("toolu_hw", {"type": "create"})]

    def agent(self, tid, name, aid, prompt="add farewell(name) with a test", stype="demo-tools:builder", ts=WORK_TS):
        given = {"description": "lane", "subagent_type": stype, "prompt": prompt, "run_in_background": True}
        if name:
            given["name"] = name
        return [w_use(tid, "Agent", given, ts=ts), w_result(tid, {"status": "async_launched", "agentId": aid}, ts=ts)]

    def work(self, extra, text=None, start=None):
        """work_after_handoff on start + extra as (kind, key) pairs, with the reason."""
        text = self.text if text is None else text
        self.put_lines((self.start if start is None else start) + list(extra))
        self.handoff.write_text(text, encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            items, reason = self.mod.work_after_handoff(self.sid, self.handoff, text.split("\n"))
        return [(kind, key) for kind, key, _ in items], reason

    def with_work(self, *lines, text=None):
        body = "\n".join(lines)
        return (text or self.text).rstrip("\n") + f"\n\n## Work After Handoff\n\n{body}\n"

    def test_M4_return_and_dispatch_count(self):
        extra = ([w_notice("a271c9067b7ac5eb2")] + self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001")
                 + [w_use("toolu_w1", "Write", {"file_path": "/work/p/app.py", "content": "x"}),
                    w_use("toolu_b1", "Bash", {"command": "cd /work/p && git commit -m x"})])
        self.assertEqual(self.work(extra), ([("return", "a271c9067b7ac5eb2"), ("agent", "farewell-sonnet-high"),
                                             ("write", "/work/p/app.py"), ("git", "commit")], None))

    def test_M4_composing_window_items_counted(self):
        start = self.start[:2]  # the /handoff input, then work, then the handoff file Write
        extra = (self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001")
                 + [w_use("toolu_w1", "Write", {"file_path": "/work/p/app.py", "content": "x"})] + self.start[2:])
        self.assertEqual(self.work(extra, start=start)[0], [("agent", "farewell-sonnet-high"), ("write", "/work/p/app.py")])

    def test_M4_after_handoff_edit_does_not_record_work(self):
        extra = self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001") + [
            w_use("toolu_e1", "Edit", {"file_path": str(self.handoff), "old_string": "x", "new_string": "y"})]
        text = self.text.rstrip("\n") + "\n\n## After Handoff\n\n- 「go on」 → decision: unchanged\n"
        self.assertEqual(self.work(extra, text=text)[0], [("agent", "farewell-sonnet-high")])

    def test_M4_mtime_ignored(self):
        extra = self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001")
        first = self.work(extra)
        for stamp in (1_000_000_000, 4_000_000_000):
            with self.subTest(mtime=stamp):
                self.handoff.write_text(self.text, encoding="utf-8")
                os.utime(self.handoff, (stamp, stamp))
                with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
                    items, reason = self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n"))
                self.assertEqual(([(k, key) for k, key, _ in items], reason), first)

    def test_M4_named_first_return_not_counted(self):
        # valid.md names `review-high (a1b2c3d4)` in Live subagents
        self.assertEqual(self.work([w_notice("a1b2c3d4")]), ([], None))
        self.assertEqual(self.work([w_teammate("review-high", w_idle("review-high"))]), ([], None))

    def test_M4_send_to_named_lane_counts(self):
        extra = [w_notice("a1b2c3d4"), w_use("toolu_s1", "SendMessage", {"to": "a1b2c3d4", "message": "check part 2"}),
                 w_notice("a1b2c3d4", ts="2026-11-12T13:45:00.000Z")]
        self.assertEqual(self.work(extra)[0], [("send", "a1b2c3d4"), ("return", "a1b2c3d4")])

    def test_M4_carried_lane_resend_counts(self):
        # no Agent call in this transcript: the lane came from an earlier session, joined by Live `<name> (<id>)`
        same_round = [w_notice("a1b2c3d4"), w_teammate("review-high", w_idle("review-high"))]
        self.assertEqual(self.work(same_round)[0], [])
        extra = same_round + [w_use("toolu_s1", "SendMessage", {"to": "review-high", "message": "check part 2"}),
                              w_notice("a1b2c3d4", ts="2026-11-12T13:45:00.000Z"),
                              w_teammate("review-high", w_idle("review-high"), ts="2026-11-12T13:45:01.000Z")]
        self.assertEqual(self.work(extra)[0], [("send", "review-high"), ("return", "a1b2c3d4")])

    def test_M4_work_section_records_each_item(self):
        twice = (self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001")
                 + self.agent("toolu_a2", "farewell-sonnet-high", "a9f0000000000002"))
        one = self.with_work("- agent farewell-sonnet-high → dispatched, returned FAREWELL-DONE")
        self.assertEqual(self.work(twice, text=one)[0], [("agent", "farewell-sonnet-high")])
        both = self.with_work("- agent `farewell-sonnet-high` → first", "- agent farewell-sonnet-high → second")
        self.assertEqual(self.work(twice, text=both)[0], [])
        write = [w_use("toolu_w1", "Write", {"file_path": "/work/p/src/app.py", "content": "x"})]
        cases = {"- write /work/p/src/app.py → added farewell": [], "- write src/app.py → added farewell": [],
                 "- write `/work/p/src/app.py` → added farewell": [],
                 "- write app.py → added farewell": [("write", "/work/p/src/app.py")],
                 "- write /work/p/src/app.pyc → x": [("write", "/work/p/src/app.py")],
                 "- agent /work/p/src/app.py → x": [("write", "/work/p/src/app.py")],
                 "  note: write /work/p/src/app.py": [("write", "/work/p/src/app.py")]}
        for line, left in cases.items():
            with self.subTest(item=line):
                self.assertEqual(self.work(write, text=self.with_work(line))[0], left)

    def test_M4_body_prose_is_not_a_record(self):
        text = set_section(self.text, "Exact Next Step", "1. Wait for farewell-sonnet-high, then merge.", sep=False)
        extra = self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001")
        self.assertEqual(self.work(extra, text=text)[0], [("agent", "farewell-sonnet-high")])

    def test_M4_writer_lane_excluded(self):
        sub = self.home / ".claude" / "projects" / "-tmp-demo" / self.sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-w1.jsonl").write_text(w_use("toolu_x1", "Bash", {
            "command": f"cat > {self.handoff} <<'EOF'\nbody\nEOF"}) + "\n", encoding="utf-8")
        extra = (self.agent("toolu_a1", "handoffwriter-opus-high", "w1", prompt="write the handoff file")
                 + [w_notice("w1"), w_use("toolu_s1", "SendMessage", {"to": "handoffwriter-opus-high", "message": "fix it"}),
                    w_notice("w1", ts="2026-11-12T13:45:00.000Z")])
        self.assertEqual(self.work(extra), ([], None))
        (sub / "agent-w2.jsonl").write_text(w_use("toolu_x2", "Bash", {
            "command": f"printf 'x' | tee -a {self.handoff}"}) + "\n", encoding="utf-8")
        (sub / "agent-w3.jsonl").write_text(w_use("toolu_x3", "Edit", {
            "file_path": str(self.handoff), "old_string": "a", "new_string": "b"}) + "\n", encoding="utf-8")
        extra = self.agent("toolu_a2", "tee-sonnet-medium", "w2") + self.agent("toolu_a3", "edit-sonnet-medium", "w3")
        self.assertEqual(self.work(extra), ([], None))

    def test_M4_reading_lane_is_counted(self):
        # fix pass M: only a write to the handoff file makes a writer lane; naming or reading it does not
        sub = self.home / ".claude" / "projects" / "-tmp-demo" / self.sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-r1.jsonl").write_text(w_use("toolu_x1", "Bash", {
            "command": f"grep -n Live {self.handoff} > /work/p/live.txt"}) + "\n", encoding="utf-8")
        extra = (self.agent("toolu_a1", "reader-haiku-low", "r1", prompt=f"read {self.handoff} and list its Live items")
                 + self.agent("toolu_a2", "notes-sonnet-medium", "r2",
                              prompt="append the closed items to ~/.claude/handoffs/x.tmp")
                 + [w_notice("r1"), w_teammate("notes-sonnet-medium", w_idle("notes-sonnet-medium"))])
        self.assertEqual(self.work(extra)[0], [("agent", "reader-haiku-low"), ("agent", "notes-sonnet-medium"),
                                               ("return", "r1"), ("return", "notes-sonnet-medium")])

    def test_M4_live_plan_text_is_not_a_record(self):
        # fix pass H: only the name value `<name> (<id>)` of a Live item records; after-return, result and the other
        # keys are plans, and an unnamed Agent's subagent_type is no Live key
        cases = {
            "after-return": live_item("review-high", item_id="a1b2c3d4",
                                      after_return="dispatch `farewell-sonnet-high` to add farewell(name)"),
            "result": live_item("review-high", item_id="a1b2c3d4",
                                result="/work/p/farewell-sonnet-high/result.md"),
        }
        extra = self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001")
        for label, item in cases.items():
            with self.subTest(field=label):
                text = set_section(self.text, "Session State", state_section(subagents=item))
                self.assertEqual(self.work(extra, text=text)[0], [("agent", "farewell-sonnet-high")])
        text = set_section(self.text, "Session State", state_section(subagents=live_item(
            "review-high", item_id="a1b2c3d4", does="runs an Explore pass over the diff")))
        unnamed = self.agent("toolu_a2", None, "a9f0000000000002", stype="Explore")
        self.assertEqual(self.work(unnamed, text=text)[0], [("agent", "Explore")])
        named = set_section(self.text, "Session State", state_section(subagents=live_item(
            "farewell-sonnet-high", item_id="a9f0000000000001")))
        self.assertEqual(self.work(extra, text=named)[0], [])

    def test_M4_plain_teammate_message_is_not_a_return(self):
        # fix pass M: a teammate's plain text (a question, an FYI) does not close the round; its result notice does
        self.assertEqual(self.work([w_teammate("lane-q", "Which file holds the parser?")])[0], [])
        extra = [w_teammate("lane-q", "Which file holds the parser?"),
                 w_use("toolu_s1", "SendMessage", {"to": "lane-q", "message": "src/parse.py"}),
                 w_teammate("lane-q", w_idle("lane-q"))]
        self.assertEqual(self.work(extra)[0], [("send", "lane-q"), ("return", "lane-q")])

    def test_M4_closed_key_records_first_return(self):
        text = self.text.rstrip("\n") + ("\n\n## Closed (pointers)\n\n- 1 items closed → /work/p/history.md "
                                         "(keys: a5c0000000000001)\n")
        self.assertEqual(self.work([w_notice("a5c0000000000001")], text=text)[0], [])
        self.assertEqual(self.work([w_notice("a5c0000000000001")])[0], [("return", "a5c0000000000001")])

    def test_M4_git_prefixes(self):
        reads = ["git --no-pager log -3", "git --git-dir=/r/.git status", "env GIT_PAGER=cat git diff"]
        writes = ["git --git-dir=/r/.git commit -m x", "env A=1 git commit -m y", "command git push",
                  "sudo git checkout main", "sudo -u dev git pull", "git -c a=b --no-pager reset --hard"]
        calls = [w_use(f"toolu_g{n}", "Bash", {"command": cmd}) for n, cmd in enumerate(reads + writes)]
        self.assertEqual(self.work(calls)[0], [("git", "commit"), ("git", "commit"), ("git", "push"),
                                               ("git", "checkout"), ("git", "pull"), ("git", "reset")])

    def test_M4_unexpected_error_names_its_type(self):
        self.put_lines(self.start)
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), \
                mock.patch.object(self.mod, "work_items", side_effect=TypeError("boom")):
            self.assertEqual(self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n")),
                             ([], "transcript format unknown (TypeError)"))

    def test_M4_teammate_protocol_json_excluded(self):
        extra = [w_teammate("lane-a", json.dumps({"type": "shutdown_request", "reason": "done"}, separators=(",", ":"))),
                 w_teammate("lane-b", json.dumps({"type": "plan_approval_request", "plan": "x"}, separators=(",", ":"))),
                 w_teammate("lane-c", w_idle("lane-c", result=None)),
                 w_teammate("lane-x", w_idle("lane-x")),
                 w_use("toolu_s1", "SendMessage", {"to": "lane-a", "message": {"type": "shutdown_request"}}),
                 w_use("toolu_s2", "SendMessage", {"to": "lane-b", "message": '{"type":"shutdown_response","approve":true}'})]
        self.assertEqual(self.work(extra)[0], [("return", "lane-x")])

    def test_M4_same_round_notices_counted_once(self):
        extra = [w_notice("t1", queued=True), w_notice("t1"), w_teammate("lane-y", w_idle("lane-y")),
                 w_teammate("lane-y", w_idle("lane-y", result="DONE again"))]
        self.assertEqual(self.work(extra)[0], [("return", "t1"), ("return", "lane-y")])

    def test_M4_runner_and_scheduled(self):
        text = set_section(self.text, "Session State", state_section())
        extra = [w_use("toolu_r1", "Bash", {"command": "pytest -q", "run_in_background": True, "description": "suite"}),
                 w_result("toolu_r1", {"stdout": "", "backgroundTaskId": "bx1"}),
                 w_use("toolu_k1", "ScheduleWakeup", {"delaySeconds": 600, "reason": "check the suite", "prompt": "go"}),
                 w_use("toolu_k2", "ScheduleWakeup", {"stop": True})]
        self.assertEqual(self.work(extra, text=text)[0], [("runner", "bx1"), ("scheduled", "check the suite")])
        live = set_section(self.text, "Session State", state_section(runners=live_item("suite", item_id="bx1"),
                                                                    scheduled=scheduled_item("check the suite")))
        self.assertEqual(self.work(extra, text=live)[0], [])  # fix pass 2: the Live scheduled name is the schedule's key

    def test_M4_git_table(self):
        reads = ["git stash list", "git tag -l", "git apply --check p.diff", "git branch --show-current",
                 "git add -A --dry-run", "git status", "git log --oneline -3 && git diff"]
        writes = ["git branch -D x", "git pull", "git rm a", "git -C /r mv a b", "X=1 git commit -m y"]
        calls = [w_use(f"toolu_g{n}", "Bash", {"command": cmd}) for n, cmd in enumerate(reads + writes)]
        self.assertEqual(self.work(calls)[0],
                         [("git", "branch"), ("git", "pull"), ("git", "rm"), ("git", "mv"), ("git", "commit")])

    def test_M4_procedure_excluded(self):
        results = self.home / ".claude" / "handoffs" / "results" / "x.md"
        extra = [w_use("toolu_p1", "Write", {"file_path": str(results), "content": "x"}),
                 w_use("toolu_p2", "Write", {"file_path": "/work/p/scratch/tmp/handoff-body.md", "content": "x"}),
                 w_use("toolu_p3", "Bash", {"command": "devenv-py /x/scripts/check_handoff.py h.md --git yes && git add h"}),
                 w_use("toolu_p4", "Read", {"file_path": "/work/p/app.py"}), w_use("toolu_p5", "ListAgents", {}),
                 w_use("toolu_p6", "TaskStop", {"task_id": "a1"}),
                 w_use("toolu_p7", "Edit", {"file_path": "/elsewhere/2026-11-12-work-session.tmp", "old_string": "a",
                                            "new_string": "b"})]
        # fix pass 2: only the script piece of toolu_p3 is the procedure; its `git add h` piece is work
        self.assertEqual(self.work(extra), ([("git", "add")], None))

    def test_M4_not_checked_reasons(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertEqual(self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n")),
                             ([], "transcript not found"))
        self.assertEqual(self.work([], start=self.start[:1] + self.start[2:]), ([], "no /handoff input in transcript"))
        path = self.put_lines(self.start)
        copy = self.home / ".claude" / "projects" / "zz-copy" / path.name
        copy.parent.mkdir(parents=True)
        copy.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertEqual(self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n")),
                             ([], self.mod.COPIES_REASON))
        copy.unlink()
        with mock.patch.object(self.mod, "TRANSCRIPT_MAX_BYTES", 10):
            self.assertEqual(self.work([]), ([], "transcript too large"))

    def test_M4_writer_side_fails_until_recorded(self):
        self.put_lines(self.start + self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001"))
        text = self.text.rstrip("\n") + "\n\n## Before Handoff\n\n- 「do the work」 → unrelated\n"
        proc = self.gate(text)
        self.assertFailsWith(proc, WORK_HEAD.format(n=1))
        self.assertIn("  - agent farewell-sonnet-high → ", proc.stdout.splitlines())
        self.assertEqual(self.record()["fail_codes"], {"after-handoff-work": 1})
        self.assertIn("after-handoff-work", self.mod.FAIL_CODES)
        recorded = text.rstrip("\n") + "\n\n## Work After Handoff\n\n- agent farewell-sonnet-high → dispatched\n"
        proc = self.gate(recorded)
        self.assertPasses(proc)
        self.assertNotIn("work item(s)", proc.stdout)

    # --- fix pass 2 (m4-after-handoff-exec-judge-verdict.md, m4-after-handoff-exec-verdict.r2.md) -------------
    def sub_lane(self, aid, *records):
        """A subagent transcript for lane `aid` holding the given records."""
        sub = self.home / ".claude" / "projects" / "-tmp-demo" / self.sid / "subagents"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / f"agent-{aid}.jsonl").write_text("\n".join(records) + "\n", encoding="utf-8")

    def test_M4_unwritten_later_handoff_keeps_window(self):
        # judge H: a later /handoff input that dies before writing the file does not empty the window
        work = (self.agent("toolu_a1", "impl-opus-high", "a9f0000000000009") + [
            w_use("toolu_w1", "Write", {"file_path": "/work/p/app.py", "content": "x"}),
            w_use("toolu_b1", "Bash", {"command": "cd /work/p && git commit -am x && git push"})])
        found = [("agent", "impl-opus-high"), ("write", "/work/p/app.py"), ("git", "commit"), ("git", "push")]
        again = [w_use("toolu_handoff2", "Skill", {"skill": "devenv:handoff"}, ts="2026-11-12T16:00:00.000Z"),
                 w_use("toolu_hs", "Bash", {"command": "devenv-py scripts/handoff_state.py /work/p"},
                       ts="2026-11-12T16:00:05.000Z")]
        self.assertEqual(self.work(work + again), (found, None))
        edited = again + [w_use("toolu_hw2", "Edit", {"file_path": str(self.handoff), "old_string": "x", "new_string": "y"},
                                ts="2026-11-12T16:01:00.000Z")]
        self.assertEqual(self.work(work + edited), (found, None))  # fix pass 3: an Edit does not move the baseline
        written = again + [w_use("toolu_hw2", "Write", {"file_path": str(self.handoff), "content": "y"},
                                 ts="2026-11-12T16:01:00.000Z"),
                           w_result("toolu_hw2", {"type": "update"}, ts="2026-11-12T16:01:01.000Z")]
        self.assertEqual(self.work(work + written), ([], None))  # the later /handoff wrote the file: it is the baseline
        self.sub_lane("w9", w_use("toolu_x", "Write", {"file_path": str(self.handoff), "content": "x"}))
        by_lane = again + self.agent("toolu_a9", "handoffwriter-opus-high", "w9", ts="2026-11-12T16:01:00.000Z")
        self.assertEqual(self.work(work + by_lane), ([], None))  # ... and so does a writer lane's write

    def test_M4_same_name_new_id_counts(self):
        # judge M1 = r2 M: when the Live item and the call both carry an id, only the id matches
        text = set_section(self.text, "Session State", state_section(subagents=live_item(
            "x-sonnet-high", item_id="a9f0000000000001")))
        extra = self.agent("toolu_a2", "x-sonnet-high", "a9f0000000000002") + [w_notice("a9f0000000000002")]
        self.assertEqual(self.work(extra, text=text)[0], [("agent", "x-sonnet-high"), ("return", "a9f0000000000002")])
        by_name = (self.agent("toolu_a2", "x-sonnet-high", "a9f0000000000002")
                   + [w_teammate("x-sonnet-high", w_idle("x-sonnet-high"))])
        self.assertEqual(self.work(by_name, text=text)[0], [("agent", "x-sonnet-high"), ("return", "x-sonnet-high")])
        old = [w_notice("a9f0000000000001"), w_teammate("x-sonnet-high", w_idle("x-sonnet-high"))]
        self.assertEqual(self.work(old, text=text)[0], [])  # the Live lane itself, by id and by name
        no_id = set_section(self.text, "Session State", state_section(subagents=live_item("x-sonnet-high", item_id=None)))
        self.assertEqual(self.work(extra, text=no_id)[0], [])  # one side without an id: the name decides
        other = self.agent("toolu_a3", "y-sonnet-high", "a9f0000000000003")
        self.assertEqual(self.work(other, text=text)[0], [("agent", "y-sonnet-high")])

    def test_M4_writer_lane_writes_only_the_handoff(self):
        # judge M (writer) + r2 L (basename): a lane counts as the writer only when every write it makes is the
        # handoff file (full path) and it runs no git call that changes state
        real = [w_use("toolu_x1", "Edit", {"file_path": str(self.handoff), "old_string": "a", "new_string": "b"})]
        cases = {
            "edit plus another write": real + [w_use("toolu_x2", "Write", {"file_path": "/work/p/app.py", "content": "x"})],
            "edit plus a redirect elsewhere": real + [w_use("toolu_x3", "Bash", {"command": "echo x > /work/p/app.py"})],
            "edit plus git commit": real + [w_use("toolu_x4", "Bash", {"command": "cd /work/p && git commit -am x"})],
            "a copy of the same name": [w_use("toolu_x5", "Write", {
                "file_path": f"/tmp/probe/home/.claude/handoffs/{self.handoff.name}", "content": "x"})],
        }
        for label, records in cases.items():
            with self.subTest(lane=label):
                self.sub_lane("c1", *records)
                extra = self.agent("toolu_c", "replay-opus-high", "c1") + [w_notice("c1")]
                self.assertEqual(self.work(extra)[0], [("agent", "replay-opus-high"), ("return", "c1")])
        self.sub_lane("c1", *real, w_use("toolu_x6", "Bash", {"command": f"cat {self.handoff} >/dev/null 2>&1"}))
        self.assertEqual(self.work(self.agent("toolu_c", "replay-opus-high", "c1") + [w_notice("c1")])[0], [])

    def test_M4_script_pieces_only_skipped(self):
        # judge M: only the piece that runs a handoff script is left out, judged by the end name of what it runs
        cases = {
            "cd /work/p && git add scripts/check_handoff.py && git commit -m x && git push origin main":
                [("git", "add"), ("git", "commit"), ("git", "push")],
            "python3 scripts/check_handoff.py F; git push origin main": [("git", "push")],
            "devenv-py /x/scripts/handoff_state.py /work/p | tail -3": [],
            "uv run --no-project python /x/scripts/run_report.py --last 3": [],
        }
        for command, found in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.work([w_use("toolu_b", "Bash", {"command": command})])[0], found)
        bg = [w_use("toolu_b3", "Bash", {"command": "python3 -m unittest tests/test_check_handoff.py", "run_in_background": True}),
              w_result("toolu_b3", {"backgroundTaskId": "bx1"}),
              w_use("toolu_b4", "Bash", {"command": "cd /x && devenv-py scripts/check_handoff.py h.md", "run_in_background": True}),
              w_result("toolu_b4", {"backgroundTaskId": "bx2"})]
        self.assertEqual(self.work(bg)[0], [("runner", "bx1")])

    def test_M4_shell_wrappers_and_reserved_words(self):
        # judge M: reserved words and wrappers are skipped and `-c` strings are read again
        cases = {"if true; then git commit -m x; fi": "commit", "for f in a b; do git add $f; done": "add",
                 "timeout 60 git push": "push", "timeout -k 5 60 git push": "push", "bash -c 'git push'": "push",
                 "sh -lc 'cd /r && git commit -m \"a; b\"'": "commit", "zsh -c \"git pull\"": "pull",
                 "env -u GIT_DIR git commit -m x": "commit", "env -S 'git push' ": "push", "nice -n 5 git rebase main": "rebase",
                 "nohup git push &": "push", "! git merge x": "merge", "while true; do git stash; done": "stash",
                 "{ git reset --hard; }": "reset"}
        for command, sub in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.work([w_use("toolu_b", "Bash", {"command": command})])[0], [("git", sub)])
        quiet = ["command -v git", "echo 'git push'", "cat > /work/p/n.md <<'EOF'\ngit push\nEOF", "# git push"]
        for command in quiet:
            with self.subTest(command=command):
                self.assertEqual(self.work([w_use("toolu_b", "Bash", {"command": command})])[0], [])

    def test_M4_schedule_needs_a_live_scheduled_key(self):
        # judge M: a Live scheduled field other than none records only the schedule its key names
        sched = set_section(self.text, "Session State", state_section(scheduled=scheduled_item("check the suite")))
        cron = [w_use("toolu_c1", "CronCreate", {"cron": "*/5 * * * *", "prompt": "merge every open PR and push main"})]
        self.assertEqual(self.work(cron, text=sched)[0], [("scheduled", "merge every open PR and push main")])
        wake = [w_use("toolu_k1", "ScheduleWakeup", {"delaySeconds": 600, "reason": "check the suite", "prompt": "go"})]
        self.assertEqual(self.work(wake, text=sched)[0], [])
        monitor = [w_use("toolu_m1", "Monitor", {"description": "watch the log", "command": "tail -f x"}),
                   w_result("toolu_m1", {"taskId": "m77"})]
        self.assertEqual(self.work(monitor, text=sched)[0], [("runner", "m77")])

    def test_M4_backtick_keys_recordable(self):
        # judge M: the checker's own line, backticks and all, records the item when copied
        cases = [[w_use("toolu_r1", "Bash", {"command": "sleep 600", "run_in_background": True,
                                             "description": "run `pytest` for the lane"}), w_result("toolu_r1", "Error")],
                 [w_use("toolu_m1", "Monitor", {"description": "watch `log` file", "command": "tail -f x"}),
                  w_result("toolu_m1", "Error")],
                 [w_use("toolu_w1", "Write", {"file_path": "/work/p/a`b.md", "content": "x"})]]
        for extra in cases:
            with self.subTest(extra=extra[0][-120:]):
                got, _ = self.work(extra)
                self.assertEqual(len(got), 1)
                line = f"- {self.mod.work_line(*got[0])} → done"
                self.assertEqual(self.work(extra, text=self.with_work(line)), ([], None))

    def test_M4_late_idle_of_a_lane_returned_before_baseline(self):
        # judge M: a lane whose last event before the baseline is a return is already seen
        pre = (self.agent("toolu_p1", "early-sonnet-high", "a9f0000000000005", ts="2026-11-12T13:38:10.000Z")
               + [w_teammate("early-sonnet-high", w_idle("early-sonnet-high"), ts="2026-11-12T13:38:30.000Z")])
        start = self.start[:1] + pre + self.start[1:]
        late = [w_teammate("early-sonnet-high", w_idle("early-sonnet-high"))]  # fix pass 3: the same body again
        self.assertEqual(self.work(late, start=start)[0], [])
        resent = [w_use("toolu_s1", "SendMessage", {"to": "early-sonnet-high", "message": "part 2"}),
                  w_teammate("early-sonnet-high", w_idle("early-sonnet-high", result="DONE part 2"))]
        self.assertEqual(self.work(resent, start=start)[0], [("send", "early-sonnet-high"), ("return", "early-sonnet-high")])
        waiting = start[:3] + start[4:]  # dispatched before the baseline, no return yet: the first return counts
        self.assertEqual(self.work(late, start=waiting)[0], [("return", "early-sonnet-high")])

    def test_M4_labels_name_the_lane(self):
        # judge L: the resume shows a lane's name with its id; the label recorded verbatim also records the item
        extra = (self.agent("toolu_a1", "farewell-sonnet-high", "a9f0000000000001") + [w_notice("a9f0000000000001")]
                 + [w_use("toolu_r1", "Bash", {"command": "pytest -q", "run_in_background": True, "description": "suite"}),
                    w_result("toolu_r1", {"backgroundTaskId": "bx1"})])
        self.put_lines(self.start + extra)
        self.handoff.write_text(self.text, encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            items, _ = self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n"), labels=True)
        shown = [(kind, key) for kind, key, _ in items]
        self.assertEqual(shown, [("agent", "farewell-sonnet-high (a9f0000000000001)"),
                                 ("return", "farewell-sonnet-high (a9f0000000000001)"), ("runner", "suite (bx1)")])
        text = self.with_work(*(f"- {kind} {key} → done" for kind, key in shown))
        self.assertEqual(self.work(extra, text=text), ([], None))

    # --- fix pass 3 (m4-after-handoff-exec-judge-verdict.r2.md, m4-after-handoff-exec-verdict.r3.md) ----------
    WORK3 = [("agent", "impl-opus-high"), ("write", "/work/p/app.py"), ("git", "commit"), ("git", "push")]

    def work3(self):
        return (self.agent("toolu_a1", "impl-opus-high", "a9f0000000000009") + [
            w_use("toolu_w1", "Write", {"file_path": "/work/p/app.py", "content": "x"}),
            w_use("toolu_b1", "Bash", {"command": "cd /work/p && git commit -am x && git push"})])

    def dead(self):
        """A later /handoff input that ends before writing the file."""
        return [w_use("toolu_handoff2", "Skill", {"skill": "devenv:handoff"}, ts="2026-11-12T16:00:00.000Z"),
                w_use("toolu_hs", "Bash", {"command": "devenv-py scripts/handoff_state.py /work/p"},
                      ts="2026-11-12T16:00:05.000Z")]

    def test_M4_baseline_moves_only_by_a_whole_write(self):
        # judge M1 (B1-1..B1-4) = r3 H (probe_h H1): an append or a failed write after a later /handoff input
        h = str(self.handoff)
        later = {
            "Edit": [w_use("toolu_e9", "Edit", {"file_path": h, "old_string": "x", "new_string": "x\n- note"})],
            "MultiEdit": [w_use("toolu_e8", "MultiEdit", {"file_path": h, "edits": []})],
            "cat >>": [w_use("toolu_b9", "Bash", {"command": f"cat >> {h} <<'EOF'\n- note\nEOF"})],
            "tee -a": [w_use("toolu_b8", "Bash", {"command": f"echo x | tee -a {h} >/dev/null"})],
            "rejected Write": [w_use("toolu_hw2", "Write", {"file_path": h, "content": "y"}),
                               w_error("toolu_hw2", "PreToolUse:Write hook error: blocked")],
            "rejected Bash >": [w_use("toolu_b7", "Bash", {"command": f"cat body.md > {h}"}),
                                w_error("toolu_b7", "Permission to use Bash with command cat body.md")],
        }
        for label, records in later.items():
            with self.subTest(write=label):
                self.assertEqual(self.work(self.work3() + self.dead() + records), (self.WORK3, None))
        whole = {
            "Write": [w_use("toolu_hw2", "Write", {"file_path": h, "content": "y"}), w_result("toolu_hw2", {"type": "update"})],
            "cat >": [w_use("toolu_b6", "Bash", {"command": f"cat body.md > {h}"})],
            "tee": [w_use("toolu_b5", "Bash", {"command": f"cat body.md | tee {h} >/dev/null"})],
            "bash -c": [w_use("toolu_b4", "Bash", {"command": f"bash -c 'cat body.md > {h}'"})],
            "Exit code 1 after >": [w_use("toolu_b3", "Bash", {"command": f"cat body.md > {h} && false"}),
                                    w_error("toolu_b3", "Exit code 1")],
        }
        for label, records in whole.items():
            with self.subTest(write=label):
                self.assertEqual(self.work(self.work3() + self.dead() + records), ([], None))

    def test_M4_baseline_named_when_no_write_is_seen(self):
        # judge H (B2a-1, B2b-1): no whole write of the file is seen; the first call naming its full path decides
        hw = self.start[:2]
        h = str(self.handoff)
        script = [w_use("toolu_s1", "Write", {"file_path": "/work/p/scratch/tmp/assemble.py", "content": "x"}),
                  w_use("toolu_s2", "Bash", {"command": "python3 /work/p/scratch/tmp/assemble.py && "
                                                        f"devenv-py scripts/check_handoff.py {h} --git yes"})]
        self.assertEqual(self.work(script + self.work3() + self.dead(), start=hw), (self.WORK3, None))
        cp = [w_use("toolu_s3", "Bash", {"command": f"cp /work/p/scratch/tmp/body.md {h}"})]
        self.assertEqual(self.work(cp + self.work3() + self.dead(), start=hw), (self.WORK3, None))
        tilde = [w_use("toolu_s4", "Bash", {"command": f"cp body.md ~/.claude/handoffs/{self.handoff.name}"})]
        self.assertEqual(self.work(tilde + self.work3() + self.dead(), start=hw), (self.WORK3, None))
        later = self.work3() + self.dead() + cp  # named first after the dead input: that input is the baseline
        self.assertEqual(self.work(later, start=hw), ([], None))
        longer = [w_use("toolu_s5", "Bash", {"command": f"cp body.md {h}.bak"})]
        self.assertEqual(self.work(self.work3() + self.dead() + longer + cp, start=hw), ([], None))

    def test_M4_baseline_not_confirmed_falls_back_with_a_note(self):
        # order item 1-4: no whole write and no call naming the file: the last input, and a note when there was a
        # choice (two or more /handoff inputs)
        hw = self.start[:2]

        def run(records):
            self.put_lines(records)
            self.handoff.write_text(self.text, encoding="utf-8")
            notes = []
            with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
                items, reason = self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n"), notes=notes)
            return [(k, key) for k, key, _ in items], reason, notes

        self.assertEqual(run(hw + self.work3() + self.dead()), ([], None, [self.mod.BASELINE_NOTE]))
        self.assertEqual(self.mod.BASELINE_NOTE, "baseline not confirmed, last /handoff input used")
        self.assertEqual(run(hw + self.work3()), (self.WORK3, None, []))  # one input: nothing to choose
        line = "WARNING: after-handoff work: baseline not confirmed, last /handoff input used"
        self.put_lines(hw + self.work3() + self.dead())
        self.assertIn(line, self.gate(self.text).stdout.splitlines())
        written = [w_use("toolu_hx", "Write", {"file_path": str(self.tmp / "handoff.md"), "content": "x"})]
        self.put_lines(hw + self.work3() + self.dead() + written)
        self.assertNotIn("baseline not confirmed", self.gate(self.text).stdout)

    def test_M4_baseline_lane_write_with_other_writes(self):
        # judge H (B2c-1, B2d-1): a lane's Write of the file confirms the baseline even when the lane writes more
        hw = self.start[:2]
        hist = str(self.home / ".claude" / "handoffs" / "history" / "demo-1234.md")
        self.sub_lane("w9", w_use("x1", "Write", {"file_path": str(self.handoff), "content": "x"}),
                      w_use("x2", "Bash", {"command": f"cat >> \"{hist}\" <<'EOF'\n2026-11-12 · k · ended · none\nEOF"}))
        lane = self.agent("toolu_a9", "handoffwriter-opus-high", "w9") + [w_notice("w9")]
        self.assertEqual(self.work(lane + self.work3() + self.dead(), start=hw), (self.WORK3, None))
        self.sub_lane("w8", w_use("x1", "Write", {"file_path": str(self.handoff), "content": "x"}),
                      w_use("x3", "Write", {"file_path": "/work/p/scratch/plans/next-plan.md", "content": "x"}))
        lane = self.agent("toolu_a8", "handoffwriter-opus-high", "w8") + [w_notice("w8")]
        self.assertEqual(self.work(lane + self.work3() + self.dead(), start=hw),
                         ([("agent", "handoffwriter-opus-high"), ("return", "w8")] + self.WORK3, None))
        self.sub_lane("w7", w_use("x1", "Write", {"file_path": str(self.handoff), "content": "x"}),
                      w_error("x1", "PreToolUse:Write hook error: blocked"))
        lane = self.agent("toolu_a7", "handoffwriter-opus-high", "w7")
        # the lane's only Write failed: the dead input is the last one, so the window starts there
        self.assertEqual(self.work(lane + self.work3() + self.dead(), start=hw), ([], None))

    def test_M4_writer_lane_procedure_writes(self):
        # judge M2 (B2c-0, B2f, exp2_loop) = r3 M2 (probe W1): the procedure's own writes keep a lane the writer
        hw = self.start[:2]
        h = str(self.handoff)
        write_h = w_use("x1", "Write", {"file_path": h, "content": "x"})
        own = {
            "history append": w_use("x2", "Bash", {"command": "cat >> \"{}\" <<'EOF'\n2026-11-12 · k · ended · none\nEOF".format(
                self.home / ".claude" / "handoffs" / "history" / "demo-1234.md")}),
            "results file": w_use("x3", "Write", {"file_path": str(self.home / ".claude/handoffs/results/abc-review.md"),
                                                  "content": "r"}),
            "checker output to a log": w_use("x4", "Bash", {"command": f"devenv-py scripts/check_handoff.py {h} "
                                                                      "> /work/p/check.out 2>&1; tail -3 /work/p/check.out"}),
            "redirect to /tmp": w_use("x5", "Bash", {"command": "grep -n x /work/p/a.py > /tmp/grep.out"}),
            "a tmp component": w_use("x6", "Write", {"file_path": "/work/p/scratch/tmp/draft.md", "content": "d"}),
        }
        for label, record in own.items():
            with self.subTest(write=label):
                self.sub_lane("c1", write_h, record)
                self.assertEqual(self.work(self.agent("toolu_c", "writer-opus-high", "c1") + [w_notice("c1")], start=hw),
                                 ([], None))
        elsewhere = {
            "another home's handoffs": w_use("x7", "Write", {"file_path": "/tmp2/home/.claude/handoffs/x.md", "content": "x"}),
            "a work file": w_use("x8", "Bash", {"command": "echo x > /work/p/app.py"}),
        }
        for label, record in elsewhere.items():
            with self.subTest(write=label):
                self.sub_lane("c1", write_h, record)
                self.assertEqual(self.work(self.agent("toolu_c", "writer-opus-high", "c1") + [w_notice("c1")], start=hw)[0],
                                 [("agent", "writer-opus-high"), ("return", "c1")])

    def test_M4_late_notice_compared_by_body(self):
        # judge M3 (exp2_late L1, L4): a pre-baseline returned lane's later notice counts unless its body is the same
        name = "methodadv-opus-xhigh"
        pre = [user_rec("do the work", ts="2026-11-12T13:20:00.000Z", sessionId=WORK_SID)] + self.agent(
            "toolu_a1", name, "a9f0000000000001", ts="2026-11-12T13:30:00.000Z")
        send = [w_use("sm1", "SendMessage", {"to": name, "message": "follow-up 1: review with this meaning"},
                      ts="2026-11-12T13:31:00.000Z")]
        ret0 = [w_teammate(name, w_idle(name, "methodadv 반환 · 수신한 추가 지시 0건\n**판정: 다시 재야 함.** H 5 · M 7"),
                           ts="2026-11-12T13:35:00.000Z")]
        ret1 = [w_teammate(name, w_idle(name, "methodadv 반환 · 수신한 추가 지시 1건\n판정이 바뀜: H 5 · M 1"),
                           ts="2026-11-12T13:50:00.000Z")]
        ho = self.start[1:]
        self.assertEqual(self.work(ret1, start=pre + send + ret0 + ho)[0], [("return", name)])  # L1
        self.assertEqual(self.work(ret1, start=pre + ret0 + ho)[0], [("return", name)])  # L4
        self.assertEqual(self.work(ret0, start=pre + ret0 + ho)[0], [])  # L3: the same notice again
        summary = json.dumps({"type": "idle_notification", "from": name, "idleReason": "available",
                              "summary": "review done"}, separators=(",", ":"))
        self.assertEqual(self.work([w_teammate(name, summary)], start=pre + [w_teammate(name, summary)] + ho)[0], [])
        recorded = self.with_work(f"- return {name} → second verdict H 5 · M 1")
        self.assertEqual(self.work(ret1, start=pre + ret0 + ho, text=recorded), ([], None))

    def test_M4_message_gate_uses_the_baseline(self):
        # judge M4 (exp2_state M1, M2) = r3 L3: the message gate takes the same baseline as the work check
        said = user_rec("stop the merge, use plan B", ts="2026-11-12T13:45:00.000Z", sessionId=WORK_SID)
        typed = user_rec("<command-name>/handoff</command-name>\n<command-args>keep plan B</command-args>",
                         ts="2026-11-12T16:00:00.000Z", sessionId=WORK_SID)

        def gates(records, path=self.handoff):
            self.put_lines(records)
            self.handoff.write_text(self.text, encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
                got = self.mod.handoff_gates(self.sid, self.text.split("\n"), path)
            return [text for text, _ in got["after"]], [text for text, _, _ in got["targets"]]

        self.assertEqual(gates(self.start + [said] + self.dead()),
                         (["stop the merge, use plan B"], ["do the work"]))  # M1
        self.assertEqual(gates(self.start + self.work3() + [said] + self.dead())[0], ["stop the merge, use plan B"])  # M2
        self.assertEqual(gates(self.start + [said, typed])[0], ["stop the merge, use plan B", "keep plan B"])
        self.assertEqual(gates(self.start + [said] + self.dead(), path=None),
                         ([], ["do the work", "stop the merge, use plan B"]))  # no path: the last input, as before
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertEqual(self.mod.handoff_gates(self.sid, self.text.split("\n"))["after"], [])

    def test_M4_rejected_agent_not_counted(self):
        # judge L2 (exp2_failed_write D1): an Agent call a hook rejected never launched
        denied = [w_use("toolu_ax", "Agent", {"name": "x-sonnet-high", "subagent_type": "t", "prompt": "p"}),
                  w_error("toolu_ax", "PreToolUse:Agent hook error: [gate] no order")]
        self.assertEqual(self.work(denied), ([], None))
        self.assertEqual(self.work(self.agent("toolu_ay", "y-sonnet-high", "a9f0000000000003")),
                         ([("agent", "y-sonnet-high")], None))

    def test_M4_redirects_read_before_quotes_are_removed(self):
        # r3 L2 + judge L3: a quoted `>` is no redirect; `tee -a F >/dev/null` writes F; `bash -c` is read again
        h = str(self.handoff)
        forms = self.mod.handoff_forms(h)
        cases = {
            f"grep -c '>' {h}": (False, False),
            f"grep -c \">\" {h}": (False, False),
            f"echo x | tee -a {h} >/dev/null": (True, False),
            f"echo x | tee {h} > /dev/null": (True, False),
            f"bash -c 'echo x > {h}'": (True, False),
            f"sh -c \"echo x >> {h}\" && echo y > /work/p/o.txt": (True, True),
        }
        for command, want in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.mod.handoff_writes({"command": command}, "Bash", forms, "/work/p"), want)

    # --- fix pass 4 (m4-after-handoff-exec-judge-verdict.r3.md) -----------------------------------------------
    @staticmethod
    def typed_handoff(args, ts):
        """A typed `/handoff <args>` record as the user-level link command leaves it (a Skill call follows)."""
        return json.dumps({"type": "user", "timestamp": ts, "sessionId": WORK_SID, "origin": {"kind": "human"},
                           "message": {"role": "user", "content": "<command-message>handoff</command-message>\n"
                                       f"<command-name>/handoff</command-name>\n<command-args>{args}</command-args>"}})

    def wrapped(self, args="keep the the plan", ts="2026-11-12T13:39:00.000Z", tid="toolu_sk1"):
        """One /handoff run through the link command: the typed record, then the Skill call right after it."""
        return [self.typed_handoff(args, ts), w_use(tid, "Skill", {"skill": "devenv:handoff"}, ts=ts)]

    def test_M4_wrapper_arguments_stay_a_target(self):
        # r4 M (exp3_msgs B): the typed record and the Skill call after it are one /handoff; its arguments stay
        said = user_rec("do the work", ts="2026-11-12T13:38:00.000Z", sessionId=WORK_SID)
        wrote = [w_use("toolu_hw", "Write", {"file_path": str(self.handoff), "content": "x"}),
                 w_result("toolu_hw", {"type": "create"})]

        def targets(records):
            self.put_lines(records)
            self.handoff.write_text(self.text, encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
                got = self.mod.handoff_gates(self.sid, self.text.split("\n"), self.handoff)
            return [text for text, _, _ in got["targets"]]

        self.assertEqual(targets([said, self.typed_handoff("keep the the plan", "2026-11-12T13:39:00.000Z")] + wrote),
                         ["do the work", "keep the the plan"])  # without the link command: the typed input itself
        self.assertEqual(targets([said] + self.wrapped() + wrote), ["do the work", "keep the the plan"])
        self.assertEqual(targets([said] + self.wrapped(args="") + wrote), ["do the work"])  # no arguments, none made up
        later = self.wrapped("and note the rollback", "2026-11-12T16:00:00.000Z", "toolu_sk2")
        wrote2 = [w_use("toolu_hw2", "Write", {"file_path": str(self.handoff), "content": "y"}),
                  w_result("toolu_hw2", {"type": "update"})]
        self.assertEqual(targets([said] + self.wrapped() + wrote + later + wrote2),
                         ["do the work", "and note the rollback"])  # the second run's own arguments, not the first's

    def test_M4_write_without_a_result_is_not_whole(self):
        # r4 L (exp3_baseline): a Write the session ended on (no result at all) did not write the file
        h = str(self.handoff)
        bare = [w_use("toolu_hw2", "Write", {"file_path": h, "content": "y"}, ts="2026-11-12T16:01:00.000Z")]
        done = bare + [w_result("toolu_hw2", {"type": "update"}, ts="2026-11-12T16:01:01.000Z")]
        self.assertEqual(self.work(self.work3() + self.dead() + bare), (self.WORK3, None))
        self.assertEqual(self.work(self.work3() + self.dead() + done), ([], None))
        self.assertEqual(self.work(self.work3() + self.dead()
                                   + [w_use("toolu_b2", "Bash", {"command": f"cat body.md > {h}"})]), ([], None))
        self.sub_lane("w9", w_use("x1", "Write", {"file_path": h, "content": "x"}))  # a lane's Write: read as before
        lane = self.agent("toolu_a9", "handoffwriter-opus-high", "w9", ts="2026-11-12T16:01:00.000Z")
        self.assertEqual(self.work(self.work3() + self.dead() + lane), ([], None))

    def test_M4_one_wrapper_run_is_one_input(self):
        # r4 L (exp3_baseline (4)): a run through the link command is one input, so no `baseline not confirmed`
        said = user_rec("do the work", ts="2026-11-12T13:38:00.000Z", sessionId=WORK_SID)

        def notes_of(records):
            self.put_lines(records)
            self.handoff.write_text(self.text, encoding="utf-8")
            notes = []
            with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
                self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n"), notes=notes)
            return notes

        self.assertEqual(notes_of([said] + self.wrapped() + self.work3()), [])
        self.put_lines([said] + self.wrapped() + self.work3())
        self.assertNotIn("baseline not confirmed", self.gate(self.text).stdout)
        twice = [said] + self.wrapped() + self.work3() + self.wrapped("again", "2026-11-12T16:00:00.000Z", "toolu_sk2")
        self.assertEqual(notes_of(twice), [self.mod.BASELINE_NOTE])
        between = [said, self.typed_handoff("a", "2026-11-12T13:39:00.000Z"), user_rec(
            "wait", ts="2026-11-12T13:39:02.000Z", sessionId=WORK_SID),
            w_use("toolu_sk1", "Skill", {"skill": "devenv:handoff"}, ts="2026-11-12T13:39:05.000Z")] + self.work3()
        self.assertEqual(notes_of(between), [self.mod.BASELINE_NOTE])  # a message between: two inputs
        self.assertEqual(notes_of([said] + self.dead() + self.work3() + self.dead()[:1]), [self.mod.BASELINE_NOTE])

    def test_M4_lane_procedure_write_under_a_linked_home(self):
        # r4 L (replay3b): a home reached through a link names the same folder by its real path too
        link = self.tmp / "linked-home"
        link.symlink_to(self.home, target_is_directory=True)
        real = self.home.resolve()
        h = str(self.handoff)
        hist = f"{real}/.claude/handoffs/history/demo-1234.md"
        self.sub_lane("c1", w_use("x1", "Write", {"file_path": h, "content": "x"}),
                      w_use("x2", "Bash", {"command": f"cat >> \"{hist}\" <<'EOF'\n2026-11-12 · k · ended · none\nEOF"}))
        records = self.start[:2] + self.agent("toolu_c", "writer-opus-high", "c1") + [w_notice("c1")]
        self.put_lines(records)
        self.handoff.write_text(self.text, encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(link), "USERPROFILE": str(link)}):
            items, reason = self.mod.work_after_handoff(self.sid, self.handoff, self.text.split("\n"))
            self.assertTrue(self.mod.is_lane_procedure_write(hist, "/work/p", False))
        self.assertEqual(([(kind, key) for kind, key, _ in items], reason), ([], None))

    def test_M4_lane_transcript_split_over_two_session_folders(self):
        # r4 L (dbg_whole): a lane whose transcript the harness split over two session folders is read whole
        h = str(self.handoff)
        other = self.home / ".claude" / "projects" / "-tmp-demo" / "11111111-1111-4111-8111-111111111111" / "subagents"
        other.mkdir(parents=True)
        (other / "agent-w9.jsonl").write_text(
            w_use("x1", "Write", {"file_path": h, "content": "x"}) + "\n", encoding="utf-8")
        hist = str(self.home / ".claude" / "handoffs" / "history" / "demo-1234.md")
        self.sub_lane("w9", w_use("x2", "Bash", {"command": f"cat >> \"{hist}\" <<'EOF'\n2026-11-12 · k · ended · none\nEOF"}))
        lane = self.agent("toolu_a9", "handoffwriter-opus-high", "w9") + [w_notice("w9")]
        self.assertEqual(self.work(lane + self.work3() + self.dead(), start=self.start[:2]), (self.WORK3, None))
        (other / "agent-w9.jsonl").write_text(  # the other half writes the work file too: not the writer
            w_use("x1", "Write", {"file_path": h, "content": "x"}) + "\n"
            + w_use("x3", "Write", {"file_path": "/work/p/app.py", "content": "x"}) + "\n", encoding="utf-8")
        self.assertEqual(self.work(lane + self.work3() + self.dead(), start=self.start[:2])[0],
                         [("agent", "handoffwriter-opus-high"), ("return", "w9")] + self.WORK3)


def w_error(tid, text, ts=WORK_TS):
    """The user record of a tool call that failed or was refused (is_error, toolUseResult an `Error: …` string)."""
    return json.dumps({"type": "user", "timestamp": ts, "sessionId": WORK_SID, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": text}]},
        "toolUseResult": f"Error: {text}"})


if __name__ == "__main__":
    unittest.main()
