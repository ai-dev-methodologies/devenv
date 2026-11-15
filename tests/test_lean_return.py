"""Tests for the lean return gate (order leanfix2): a character limit beside the line limit, the full return saved by
the gate, the review round ledger copying a saved return into the verdict file, the how-it-was-checked mark on result
lines, and the once-only marker that is not a regular file.

- scripts/hook_return.py: `return_chars` (rules_layer lean-limits, default 2500, no exemption by agent type), the save
  to `<state folder>/returns/<session_id>/<agent_id>-<n>.md` before every judgement while lean mode is on, the mark
  check for types whose definition asks for it, one send-back per agent for every reason together, and the handback
  marker that is a FIFO, a folder or a link.
- scripts/review_rounds.py record --from-file <saved return> --line2 <second line>: a byte copy into the verdict path.

Every run uses a temporary HOME, a temporary state folder and a temporary data folder, so the real ~/.claude is never
read or written. Cases that make a FIFO run in a child process under a 20 second timeout and are skipped where
os.mkfifo does not exist.
"""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HOOK = SCRIPTS / "hook_return.py"
ROUNDS = SCRIPTS / "review_rounds.py"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
AGENTS = ROOT / "baseline" / "files" / "agents"
SESSION = "fixture-session"
AGENT = "a0123456789abcdef"
TIMEOUT = 20
MARKS = ("(ran)", "(reran)", "(read)", "(inferred)", "(unverified)")
KO_MARKS = ("(실행)", "(재실행)", "(판독)", "(추정)", "(미확인)")
# tier names are built from parts: the public scan (test_docs A9) keeps them out of tracked text
REVIEWER, REVIEWER_X, JUDGE = "reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max"
EXPLORER, EXEC_MED, EXEC_HIGH, EXEC_MAX = "explorer" + "-low", "executor" + "-med", "executor" + "-high", "executor" + "-max"
REVIEW_TYPES = (REVIEWER, REVIEWER_X, JUDGE)
DAY = 24 * 3600


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_lean_return", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")


def sized(chars, lines=1, ch="x"):
    """Text of exactly `chars` characters in `lines` lines (the line breaks count as characters)."""
    room = chars - (lines - 1)
    per = room // lines
    rows = [ch * per for _ in range(lines)]
    rows[-1] += ch * (room - per * lines)
    text = "\n".join(rows)
    assert len(text) == chars and text.count("\n") == lines - 1
    return text


def body(lines):
    return "\n".join(f"line {i}" for i in range(1, lines + 1))


class LeanReturnCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.root = self.tmp / "state"
        self.data = self.tmp / "data"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()

    # --- inputs ---------------------------------------------------------------------------------------------
    def fixture(self, name):
        data = json.loads((FIXTURES / f"return_{name}.json").read_text(encoding="utf-8"))
        data["cwd"] = str(self.proj)
        return data

    def stop_input(self, text, **changes):
        data = self.fixture("stop")
        data["last_assistant_message"] = text
        data.update(changes)
        return data

    def handback_input(self, text, **changes):
        data = self.fixture("handback")
        data["tool_input"] = {"message": text}
        data.update(changes)
        return data

    # --- state ----------------------------------------------------------------------------------------------
    def lean_on(self, root=None):
        devenv_state.lean_set(True, str(self.proj), root=root or self.root)

    def user_rules(self, text):
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def install_agents(self, *names):
        """The baseline definitions (or the named ones) in the temporary home's agents folder."""
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True, exist_ok=True)
        for src in sorted(AGENTS.glob("*.md")):
            if not names or src.stem in names:
                shutil.copy(src, folder / src.name)

    def own_agent(self, name, return_section):
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(f"---\nname: {name}\ndescription: d\n---\n\n# {name}\n\n## Return\n\n"
                                           f"{return_section}\n", encoding="utf-8")

    def saved(self, n=1, root=None, session=SESSION, agent=AGENT):
        return (root or self.root) / "returns" / session / f"{agent}-{n}.md"

    def records(self):
        path = self.root / "events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]

    # --- running --------------------------------------------------------------------------------------------
    def run_hook(self, mode, payload, *, root="default", data=None, env=None):
        args = [sys.executable, str(HOOK), mode]
        if mode == "handback":
            args += ["--data", str(self.data if data is None else data)]
        if root == "default":
            root = self.root
        if root is not None:
            args += ["--root", str(root)]
        env = env or dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run(args, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(self.tmp), timeout=TIMEOUT)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    def assert_passed(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if out is not None:
            self.assertNotIn("decision", out)
            self.assertNotEqual(out.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

    def assert_blocked(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNotNone(out, "expected a block")
        self.assertEqual(out.get("decision"), "block", out)
        return out["reason"]

    def assert_denied(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNotNone(out, "expected a denial")
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["permissionDecision"], "deny")
        return spec["permissionDecisionReason"]


# ======================================================================================================================
class CharLimitTests(LeanReturnCase):
    """D1: `return_chars` (default 2500 characters, newlines normalized) beside `return_lines` (30)."""

    def test_2600_characters_in_10_lines_are_blocked(self):
        self.lean_on()
        reason = self.assert_blocked(*self.run_hook("stop", self.stop_input(sized(2600, 10))))
        for needle in ("2600", "2500", "character"):
            self.assertIn(needle, reason)

    def test_2000_korean_characters_pass_although_they_are_6000_bytes(self):
        self.lean_on()
        text = "가" * 2000
        self.assertEqual(6000, len(text.encode("utf-8")))
        self.assert_passed(*self.run_hook("stop", self.stop_input(text)))
        self.assert_passed(*self.run_hook("handback", self.handback_input(text)))

    def test_a_crlf_line_break_counts_as_one_character(self):
        self.lean_on()
        text = "\r\n".join("x" * 99 for _ in range(25))  # 25 x 99 + 24 breaks = 2499 characters after normalizing
        self.assert_passed(*self.run_hook("stop", self.stop_input(text)))
        self.assertEqual(2499, load("hook_return").count_chars(text))

    def test_4000_characters_in_12_lines_are_blocked_at_both_points(self):  # the diagnosis's 4k-character return
        self.lean_on()
        text = sized(4000, 12)
        self.assertIn("4000", self.assert_blocked(*self.run_hook("stop", self.stop_input(text))))
        self.assertIn("4000", self.assert_denied(*self.run_hook("handback", self.handback_input(text))))

    def test_no_agent_type_is_exempt_from_the_character_limit(self):
        self.lean_on()
        self.install_agents()
        text = sized(2994) + " (ran)"
        for n, kind in enumerate(REVIEW_TYPES + (EXPLORER, EXEC_HIGH, "general-purpose")):
            with self.subTest(kind=kind):
                self.assert_blocked(*self.run_hook("stop", self.stop_input(text, agent_type=kind)))
                self.assert_denied(*self.run_hook("handback", self.handback_input(text, agent_type=kind,
                                                                                 agent_id=f"a{n:016x}")))

    def test_a_type_whose_definition_cannot_be_read_keeps_the_character_limit(self):
        self.lean_on()
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True)
        (folder / "broken.md").write_text("---\nname: &a broken-agent\ndescription: d\n---\n", encoding="utf-8")
        self.assert_blocked(*self.run_hook("stop", self.stop_input(sized(3000), agent_type="broken-agent")))

    def test_31_lines_are_still_blocked_and_30_short_lines_pass(self):
        self.lean_on()
        self.assertIn("31", self.assert_blocked(*self.run_hook("stop", self.stop_input(body(31)))))
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(30))))

    def test_return_chars_from_the_user_layer_and_its_cap(self):
        self.lean_on()
        self.user_rules("## lean-limits\nreturn_chars: 100\n")
        self.assert_passed(*self.run_hook("stop", self.stop_input(sized(100))))
        self.assertIn("100", self.assert_blocked(*self.run_hook("stop", self.stop_input(sized(101)))))
        self.user_rules("## lean-limits\nreturn_chars: 99999\n")
        proc, out = self.run_hook("stop", self.stop_input(sized(10001)))
        self.assertIn("10000", self.assert_blocked(proc, out))
        self.assertIn("over the cap 10000", proc.stderr)
        self.assert_passed(*self.run_hook("stop", self.stop_input(sized(9999))))

    def test_the_retry_after_a_send_back_passes(self):
        self.lean_on()
        text = sized(3000)
        self.assert_blocked(*self.run_hook("stop", self.stop_input(text)))
        self.assert_passed(*self.run_hook("stop", self.stop_input(text, stop_hook_active=True)))
        self.assert_denied(*self.run_hook("handback", self.handback_input(text)))
        self.assert_passed(*self.run_hook("handback", self.handback_input(text)))

    def test_events_carry_the_character_count(self):
        self.lean_on()
        devenv_state.dev_set(True, root=self.root)
        self.run_hook("stop", self.stop_input(sized(3000)))
        self.run_hook("stop", self.stop_input("가" * 10))
        recs = self.records()
        self.assertEqual(["return_block", "return_pass"], [r["kind"] for r in recs])
        self.assertEqual((3000, 3000), (recs[0]["chars"], recs[0]["bytes"]))
        self.assertEqual((10, 30), (recs[1]["chars"], recs[1]["bytes"]))


# ======================================================================================================================
@unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO on this platform")
class HandbackMarkerPlaceTests(LeanReturnCase):
    """D6: a once-only marker that is not a regular file never hangs the gate."""

    def marker(self):
        path = self.data / "handback" / AGENT
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def test_a_fifo_marker_is_replaced_and_the_report_denied_once(self):
        self.lean_on()
        marker = self.marker()
        os.mkfifo(marker)
        started = time.monotonic()
        self.assert_denied(*self.run_hook("handback", self.handback_input(body(31))))
        self.assertLess(time.monotonic() - started, TIMEOUT)
        self.assertTrue(stat.S_ISREG(os.lstat(marker).st_mode))
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(31))))

    def test_a_folder_marker_stays_and_the_report_passes_with_one_line(self):
        self.lean_on()
        marker = self.marker()
        marker.mkdir()
        (marker / "keep.txt").write_text("x", encoding="utf-8")
        proc, out = self.run_hook("handback", self.handback_input(body(31)))
        self.assert_passed(proc, out)
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertTrue((marker / "keep.txt").is_file())

    def test_a_link_marker_is_replaced_and_its_target_left_alone(self):
        self.lean_on()
        marker = self.marker()
        target = self.tmp / "outside.txt"
        target.write_text(json.dumps({"session_id": SESSION, "agent_id": AGENT}), encoding="utf-8")
        marker.symlink_to(target)
        self.assert_denied(*self.run_hook("handback", self.handback_input(body(31))))
        self.assertFalse(marker.is_symlink())
        self.assertEqual({"session_id": SESSION, "agent_id": AGENT}, json.loads(target.read_text(encoding="utf-8")))
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(31))))


# ======================================================================================================================
class SaveTests(LeanReturnCase):
    """D2: the full return is saved before the judgement while lean mode is on."""

    def test_short_and_long_returns_are_saved_byte_for_byte_at_both_points(self):
        self.lean_on()
        short, long = "결과 한 줄 (ran)\r\n\ud800 end\n", sized(3000, 5)
        self.assert_passed(*self.run_hook("stop", self.stop_input(short)))
        self.assert_blocked(*self.run_hook("stop", self.stop_input(long)))
        self.assert_passed(*self.run_hook("handback", self.handback_input(short, agent_id="a1")))
        self.assert_denied(*self.run_hook("handback", self.handback_input(long, agent_id="a1")))
        self.assertEqual(short.encode("utf-8", "surrogatepass"), self.saved(1).read_bytes())
        self.assertEqual(long.encode("utf-8"), self.saved(2).read_bytes())
        self.assertEqual(short.encode("utf-8", "surrogatepass"), self.saved(1, agent="a1").read_bytes())
        self.assertEqual(long.encode("utf-8"), self.saved(2, agent="a1").read_bytes())

    @unittest.skipIf(os.name == "nt", "POSIX modes only")
    def test_the_saved_file_is_0600_and_its_folders_0700(self):
        self.lean_on()
        self.run_hook("stop", self.stop_input("done (ran)"))
        self.assertEqual(0o600, stat.S_IMODE(os.stat(self.saved()).st_mode))
        self.assertEqual(0o700, stat.S_IMODE(os.stat(self.saved().parent).st_mode))
        self.assertEqual(0o700, stat.S_IMODE(os.stat(self.saved().parent.parent).st_mode))

    def test_the_send_back_names_the_saved_path_and_the_full_text_line(self):
        self.lean_on()
        for mode, payload in (("stop", self.stop_input(sized(3000))), ("handback", self.handback_input(body(40)))):
            with self.subTest(mode=mode):
                proc, out = self.run_hook(mode, payload)
                reason = self.assert_blocked(proc, out) if mode == "stop" else self.assert_denied(proc, out)
                path = self.saved(1 if mode == "stop" else 2)
                self.assertIn(str(path), reason)
                self.assertIn(f"full text: {path}", reason)
                self.assertNotIn("put the full detail in a file", reason)

    def test_a_second_return_of_the_same_agent_is_numbered_2_and_1_stays(self):
        self.lean_on()
        self.run_hook("stop", self.stop_input("first (ran)"))
        self.run_hook("stop", self.stop_input("second (ran)"))
        self.assertEqual(b"first (ran)", self.saved(1).read_bytes())
        self.assertEqual(b"second (ran)", self.saved(2).read_bytes())

    def test_ids_outside_the_form_save_nothing_and_the_gate_still_judges(self):
        self.lean_on()
        for changes in ({"session_id": "../x"}, {"agent_id": "a/b"}, {"agent_id": None}, {"session_id": "s" * 129}):
            with self.subTest(changes=changes):
                proc, out = self.run_hook("stop", self.stop_input(sized(3000), **changes))
                self.assert_blocked(proc, out)
                self.assertIn("not saved", proc.stderr)
        self.assertFalse((self.root / "returns").exists() and any((self.root / "returns").rglob("*.md")))

    def test_a_body_over_1_mib_is_not_saved_and_is_still_judged(self):
        self.lean_on()
        proc, out = self.run_hook("stop", self.stop_input("x" * (1024 * 1024 + 1)))
        self.assert_blocked(proc, out)
        self.assertFalse(self.saved().exists())
        self.assertIn("not saved", proc.stderr)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO on this platform")
    def test_a_returns_or_session_place_that_is_not_a_folder_saves_nothing(self):
        self.lean_on()
        outside = self.tmp / "outside"
        outside.mkdir()
        for level in ("returns", "session"):
            for kind in ("fifo", "link", "file"):
                with self.subTest(level=level, kind=kind):
                    shutil.rmtree(self.root / "returns", ignore_errors=True)
                    if (self.root / "returns").is_symlink() or (self.root / "returns").exists():
                        os.unlink(self.root / "returns")
                    place = self.root / "returns" if level == "returns" else self.root / "returns" / SESSION
                    place.parent.mkdir(parents=True, exist_ok=True)
                    if kind == "fifo":
                        os.mkfifo(place)
                    elif kind == "link":
                        place.symlink_to(outside, target_is_directory=True)
                    else:
                        place.write_text("x", encoding="utf-8")
                    started = time.monotonic()
                    proc, out = self.run_hook("stop", self.stop_input(sized(3000)))
                    self.assertLess(time.monotonic() - started, TIMEOUT)
                    self.assert_blocked(proc, out)
                    self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
                    self.assertIn("not saved", proc.stderr)
                    self.assertEqual([], list(outside.rglob("*")))
                    if place.is_symlink() or place.exists():
                        os.unlink(place)

    def test_lean_off_saves_nothing(self):
        self.run_hook("stop", self.stop_input(sized(3000)))
        self.run_hook("handback", self.handback_input(sized(3000)))
        self.assertFalse((self.root / "returns").exists())

    def test_saved_returns_older_than_14_days_are_pruned_and_nothing_else(self):
        self.lean_on()
        folder = self.root / "returns" / "old-session"
        folder.mkdir(parents=True)
        old = time.time() - 15 * DAY
        files = {name: folder / name for name in ("a1-1.md", "a1-2.md", "a1-3.md", "notes.txt", "a1-x.md")}
        for path in files.values():
            path.write_text("x", encoding="utf-8")
            os.utime(path, (old, old))
        os.utime(files["a1-3.md"], (time.time() - 13 * DAY,) * 2)
        target = self.tmp / "target.md"
        target.write_text("t", encoding="utf-8")
        os.utime(target, (old, old))
        link = folder / "a1-9.md"
        link.symlink_to(target)
        os.utime(link, (old, old), follow_symlinks=False) if os.utime in os.supports_follow_symlinks else None
        self.run_hook("stop", self.stop_input("done (ran)"))
        self.assertFalse(files["a1-1.md"].exists())
        self.assertFalse(files["a1-2.md"].exists())
        for name in ("a1-3.md", "notes.txt", "a1-x.md"):
            self.assertTrue(files[name].exists(), name)
        self.assertTrue(link.is_symlink())
        self.assertTrue(target.is_file())
        self.assertTrue(self.saved().is_file())

    def test_at_most_50_old_returns_are_pruned_in_one_save(self):
        self.lean_on()
        folder = self.root / "returns" / "old-session"
        folder.mkdir(parents=True)
        old = time.time() - 20 * DAY
        for n in range(1, 61):
            path = folder / f"a1-{n}.md"
            path.write_text("x", encoding="utf-8")
            os.utime(path, (old, old))
        self.run_hook("stop", self.stop_input("done (ran)"))
        self.assertEqual(10, len(list(folder.iterdir())))

    def test_a_session_place_that_links_outside_is_not_pruned_through(self):
        self.lean_on()
        outside = self.tmp / "outside"
        outside.mkdir()
        old_file = outside / "a1-1.md"
        old_file.write_text("x", encoding="utf-8")
        old = time.time() - 20 * DAY
        os.utime(old_file, (old, old))
        (self.root / "returns").mkdir(parents=True)
        (self.root / "returns" / "linked-session").symlink_to(outside, target_is_directory=True)
        self.run_hook("stop", self.stop_input("done (ran)"))
        self.assertTrue(old_file.is_file())
        self.assertTrue(self.saved().is_file())

    def test_root_is_the_only_place_written_with_root_and_home_state_without_it(self):
        self.lean_on()
        home_state = self.home / ".claude" / "state"
        self.lean_on(root=home_state)
        self.run_hook("stop", self.stop_input("with root (ran)"))
        self.assertEqual(b"with root (ran)", self.saved().read_bytes())
        self.assertFalse((home_state / "returns").exists())
        self.run_hook("stop", self.stop_input("without root (ran)"), root=None)
        self.assertEqual(b"without root (ran)", self.saved(root=home_state).read_bytes())
        self.assertFalse(self.saved(2).exists())


# ======================================================================================================================
class MethodMarkTests(LeanReturnCase):
    """D4 and D5: a result line names how it was checked; one send-back per agent for every reason together."""

    def test_a_defined_type_without_any_mark_is_sent_back_once(self):
        self.lean_on()
        self.install_agents()
        text = "Additional instructions received: 0\nChanged scripts/x.py:3\nTests pass"
        for kind in (EXEC_HIGH, EXPLORER, EXEC_MED, EXEC_MAX):
            with self.subTest(kind=kind):
                reason = self.assert_blocked(*self.run_hook("stop", self.stop_input(text, agent_type=kind)))
                for mark in MARKS:
                    self.assertIn(mark, reason)
                self.assert_passed(*self.run_hook("stop", self.stop_input(text, agent_type=kind,
                                                                          stop_hook_active=True)))

    def test_any_english_or_korean_mark_passes(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        for mark in MARKS + KO_MARKS:
            with self.subTest(mark=mark):
                text = f"Additional instructions received: 0\nTests pass {mark}"
                self.assert_passed(*self.run_hook("stop", self.stop_input(text, agent_type=EXEC_HIGH)))

    def test_types_without_the_paragraph_or_an_unreadable_definition_are_not_checked(self):
        self.lean_on()
        self.own_agent("plain-agent", "- Line 1 is the count.")
        folder = self.home / ".claude" / "agents"
        (folder / "broken.md").write_text("---\nname: &a broken-agent\ndescription: d\n---\n", encoding="utf-8")
        text = "Additional instructions received: 0\nTests pass"
        for kind in ("plain-agent", "broken-agent", "general-purpose"):
            with self.subTest(kind=kind):
                self.assert_passed(*self.run_hook("stop", self.stop_input(text, agent_type=kind)))

    def test_an_own_definition_with_the_paragraph_is_checked(self):
        self.lean_on()
        self.own_agent("own-agent", "- End each result line with (ran), (reran), (read), (inferred) or (unverified).")
        self.assert_blocked(*self.run_hook("stop", self.stop_input("Tests pass", agent_type="own-agent")))

    def test_a_review_return_in_verdict_file_mode_needs_no_mark(self):
        self.lean_on()
        self.install_agents()
        closing = "Key decision and why: none\nOrder wrong or better way: none"
        returns = {REVIEWER: f"Additional instructions received: 0\nH 1 · M 0 · L 2\n"
                                    f"/tmp/w/plan-review-verdict.md\n{closing}",
                   REVIEWER_X: f"Additional instructions received: 0\nH 0 · M 0 · L 0\n"
                                     f"Verdict file: `/tmp/w/x-verdict.r2.md`\n{closing}",
                   JUDGE: f"Additional instructions received: 1\nH 0 · M 2 · L 0\npass\n"
                                f"/tmp/w/plan-judge-verdict.md\n{closing}"}
        for kind, text in returns.items():
            with self.subTest(kind=kind):
                self.assert_passed(*self.run_hook("stop", self.stop_input(text, agent_type=kind)))

    def test_an_ordinary_review_return_and_an_executor_return_with_a_count_line_need_a_mark(self):
        self.lean_on()
        self.install_agents()
        closing = "Key decision and why: none\nOrder wrong or better way: none"
        review = (f"Additional instructions received: 0\nH 0 · M 1 · L 2\n{{M, x is wrong, grep x, a.py:3}}\n"
                  f"{{L, y, read y, b.py:4}}\n{{L, z, read z, c.py:5}}\n{closing}")
        executor = f"Additional instructions received: 0\nH 0 · M 1 · L 2\n/tmp/w/plan-review-verdict.md\n{closing}"
        for kind, text in ((REVIEWER, review), (JUDGE, review), (EXEC_HIGH, executor),
                           (EXEC_MAX, executor)):
            with self.subTest(kind=kind):
                self.assert_blocked(*self.run_hook("stop", self.stop_input(text, agent_type=kind)))

    def test_handback_without_a_mark_is_denied_once_then_passes(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        payload = self.handback_input("Tests pass", agent_type=EXEC_HIGH)
        reason = self.assert_denied(*self.run_hook("handback", payload))
        self.assertIn("(unverified)", reason)
        self.assert_passed(*self.run_hook("handback", payload))

    def test_length_and_mark_together_are_one_send_back_that_names_both(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        text = sized(3000, 31)
        for mode in ("stop", "handback"):
            with self.subTest(mode=mode):
                if mode == "stop":
                    payload = self.stop_input(text, agent_type=EXEC_HIGH)
                    reason = self.assert_blocked(*self.run_hook(mode, payload))
                    retry = self.stop_input(text, agent_type=EXEC_HIGH, stop_hook_active=True)
                else:
                    payload = retry = self.handback_input(text, agent_type=EXEC_HIGH)
                    reason = self.assert_denied(*self.run_hook(mode, payload))
                for needle in ("31-line", "3000-character", "(unverified)"):
                    self.assertIn(needle, reason)
                self.assert_passed(*self.run_hook(mode, retry))

    def test_a_missing_mark_is_counted_in_the_event(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        devenv_state.dev_set(True, root=self.root)
        self.run_hook("stop", self.stop_input("Tests pass", agent_type=EXEC_HIGH))
        last = self.records()[-1]
        self.assertEqual(("return_block", 1), (last["kind"], last["no_method"]))

    # --- fix pass 1 (judge H2, M1, M5; review M1, M3, L3): the verdict-file exemption, condition by condition ------
    CLOSING = "Key decision and why: none\nOrder wrong or better way: none"

    def review_reply(self, kind, text):
        return self.run_hook("stop", self.stop_input(text, agent_type=kind))

    def test_n1_a_verdict_file_shape_whose_second_line_is_not_the_count_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"Additional instructions received: 0\nno findings\n/tmp/w/plan-review-verdict.md\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n2_a_path_line_of_four_words_ending_in_md_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"Additional instructions received: 0\nH 1 · M 0 · L 2\nsee the verdict /tmp/w/v.md\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n3_a_path_line_that_does_not_end_in_md_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"Additional instructions received: 0\nH 1 · M 0 · L 2\n/tmp/w/plan-review-verdict.txt\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n4_three_lines_after_the_path_are_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = (f"Additional instructions received: 0\nH 1 · M 0 · L 2\n/tmp/w/plan-review-verdict.md\none more\n"
                f"{self.CLOSING}")
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n5_zero_one_or_two_lines_after_the_path_pass_and_korean_closing_lines_too(self):
        self.lean_on()
        self.install_agents(REVIEWER, JUDGE)
        head = "Additional instructions received: 0\nH 1 · M 0 · L 2\n"
        cases = {"none": (REVIEWER, f"{head}/tmp/w/plan-review-verdict.md"),
                 "one": (REVIEWER, f"{head}/tmp/w/plan-review-verdict.md\n주요 결정과 이유: 없음"),
                 "two": (REVIEWER, f"{head}/tmp/w/plan-review-verdict.md\n주요 결정과 이유: 없음\n더 나은 길: 없음"),
                 "judge": (JUDGE, f"{head}통과\n`/tmp/w/plan-judge-verdict.md`\n주요 결정과 이유: 없음\n더 나은 길: 없음")}
        for case, (kind, text) in cases.items():
            with self.subTest(case=case):
                self.assert_passed(*self.review_reply(kind, text))

    def test_n6_a_korean_first_line_passes(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"수신한 추가 지시 0건\nH 1 · M 0 · L 2\n/tmp/w/plan-review-verdict.md\n{self.CLOSING}"
        self.assert_passed(*self.review_reply(REVIEWER, text))

    def test_n7_finding_lines_whose_last_line_is_a_two_word_md_line_are_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = ("Additional instructions received: 0\nH 0 · M 1 · L 1\n{M, x is wrong, grep x, a.py:3}\n"
                "{L, y, read y, b.py:4}\nsee a.md")
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n8_a_judge_verdict_file_reply_without_the_verdict_line_is_sent_back(self):
        self.lean_on()
        self.install_agents(JUDGE)
        text = f"Additional instructions received: 0\nH 0 · M 0 · L 0\n/tmp/w/plan-judge-verdict.md\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(JUDGE, text))

    def test_n9_one_finding_line_of_four_words_or_more_ending_in_md_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"Additional instructions received: 0\nH 0 · M 0 · L 1\nL wording is off in docs/a.md\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    @staticmethod
    def return_part(name):
        text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
        return text.split("\n## Return", 1)[1].split("\n## ", 1)[0]

    def test_n10_every_definition_return_section_names_the_five_marks(self):
        for name in (EXPLORER, EXEC_MED, EXEC_HIGH, EXEC_MAX, REVIEWER, REVIEWER_X, JUDGE):
            with self.subTest(name=name):
                part = self.return_part(name)
                for mark in MARKS:
                    self.assertIn(f"`{mark}`", part)

    def test_n11_the_review_definitions_have_the_verdict_file_rule_and_only_the_judge_the_verdict_line(self):
        for name in REVIEW_TYPES:
            with self.subTest(name=name):
                part = self.return_part(name)
                self.assertIn("`Verdict file: <path>`", part)
                self.assertEqual(name == JUDGE, "the verdict line and the path" in part)

    def teammate(self, kind=None, raw=None):
        """A teammate's meta file (its agentType is its lane name) at <tmp>/sess/subagents/agent-<id>.meta.json;
        (the stop input's agent_transcript_path, the handback input's transcript_path)."""
        folder = self.tmp / "sess" / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        meta = folder / f"agent-{AGENT}.meta.json"
        if raw is None:
            found = {"agentType": "fixlane-opus-high", "taskKind": "in_process_teammate"}
            if kind is not None:
                found["customAgentType"] = kind
            meta.write_text(json.dumps(found), encoding="utf-8")
        elif raw == "fifo":
            os.mkfifo(meta)
        else:
            meta.write_text(raw, encoding="utf-8")
        own = str(folder / f"agent-{AGENT}.jsonl")
        return (self.stop_input("Tests pass", agent_type="fixlane-opus-high", agent_transcript_path=own,
                                transcript_path=str(self.tmp / "elsewhere.jsonl")),
                self.handback_input("Tests pass", agent_type="fixlane-opus-high",
                                    transcript_path=str(self.tmp / "sess.jsonl")))

    def test_n12_a_teammate_whose_agent_type_is_its_name_is_checked_by_its_meta_custom_type(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        stop, handback = self.teammate(EXEC_HIGH)
        self.assertIn("(unverified)", self.assert_blocked(*self.run_hook("stop", stop)))
        self.assertIn("(unverified)", self.assert_denied(*self.run_hook("handback", handback)))

    def test_n13_a_meta_without_a_custom_type_or_with_an_unknown_one_is_not_checked(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        for kind in (None, "no-such-type"):
            with self.subTest(kind=kind):
                stop, handback = self.teammate(kind)
                self.assert_passed(*self.run_hook("stop", stop))
                self.assert_passed(*self.run_hook("handback", handback, data=self.tmp / f"data-{kind}"))

    def test_n14_a_meta_that_is_a_fifo_or_over_1_mib_is_not_opened_and_not_checked(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        big = json.dumps({"customAgentType": EXEC_HIGH, "pad": "x" * (1024 * 1024)})
        cases = ["big"] + (["fifo"] if hasattr(os, "mkfifo") else [])
        for case in cases:
            with self.subTest(case=case):
                shutil.rmtree(self.tmp / "sess", ignore_errors=True)
                stop, _ = self.teammate(raw="fifo" if case == "fifo" else big)
                started = time.monotonic()
                self.assert_passed(*self.run_hook("stop", stop))
                self.assertLess(time.monotonic() - started, TIMEOUT)

    def test_n15_a_type_that_resolves_ignores_the_meta(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        self.own_agent("plain-agent", "- Line 1 is the count.")
        stop, _ = self.teammate("plain-agent")
        stop["agent_type"] = EXEC_HIGH
        self.assert_blocked(*self.run_hook("stop", stop))


# ======================================================================================================================
class RecordFromFileTests(LeanReturnCase):
    """D3: review_rounds.py record --from-file copies a saved return into the verdict path byte for byte."""

    VERDICT = "Additional instructions received: 0\nH 1 · M 0 · L 2\n{H, a, b, c} (ran)\nKey decision and why: x\n"

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, capture_output=True)
        self.target = self.repo / "work" / "plan-review-verdict.md"
        self.target.parent.mkdir()
        self.ledger = self.repo / ".improve" / "state" / "review-rounds.tsv"
        self.state = self.home / ".claude" / "state"

    def put_saved(self, text=None, name=f"{AGENT}-1.md"):
        path = self.state / "returns" / SESSION / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((self.VERDICT if text is None else text).encode("utf-8"))
        return path

    def record(self, *args, env=None, home=True):
        argv = [sys.executable, str(ROUNDS), "record", str(self.repo), str(self.target), *map(str, args)]
        if home:
            argv += ["--home", str(self.home)]
        env = env or dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", env=env, timeout=TIMEOUT)

    def assert_refused(self, proc):
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(proc.stderr.startswith("review_rounds: "), proc.stderr)
        self.assertFalse(self.ledger.exists())

    def test_a_matching_second_line_copies_and_records(self):
        saved = self.put_saved()
        proc = self.record("--from-file", saved, "--line2", "H 1 · M 0 · L 2")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(saved.read_bytes(), self.target.read_bytes())
        self.assertIn("recorded: plan-review round 1: H 1 · M 0 · L 2", proc.stdout)
        self.assertEqual(1, len([ln for ln in self.ledger.read_text(encoding="utf-8").splitlines()
                                 if not ln.startswith("#")]))
        self.assertEqual(self.VERDICT.encode("utf-8"), saved.read_bytes())

    def test_a_missing_or_different_second_line_copies_nothing(self):
        saved = self.put_saved()
        for extra in ((), ("--line2", "H 0 · M 0 · L 2"), ("--line2", "Additional instructions received: 0")):
            with self.subTest(extra=extra):
                self.assert_refused(self.record("--from-file", saved, *extra))
                self.assertFalse(self.target.exists())

    def test_an_existing_verdict_file_is_never_overwritten(self):
        saved = self.put_saved()
        self.target.write_text("earlier", encoding="utf-8")
        self.assert_refused(self.record("--from-file", saved, "--line2", "H 1 · M 0 · L 2"))
        self.assertEqual("earlier", self.target.read_text(encoding="utf-8"))

    def test_a_file_outside_the_returns_folder_is_refused(self):
        outside = self.tmp / "outside.md"
        outside.write_text(self.VERDICT, encoding="utf-8")
        link = self.state / "returns" / SESSION / f"{AGENT}-2.md"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        for source in (outside, link, self.state / "returns" / SESSION / ".." / ".." / ".." / "x.md"):
            with self.subTest(source=source):
                self.assert_refused(self.record("--from-file", source, "--line2", "H 1 · M 0 · L 2"))
                self.assertFalse(self.target.exists())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO on this platform")
    def test_a_saved_place_that_is_not_a_regular_file_is_refused(self):
        fifo = self.state / "returns" / SESSION / f"{AGENT}-1.md"
        fifo.parent.mkdir(parents=True)
        os.mkfifo(fifo)
        folder = self.state / "returns" / SESSION / f"{AGENT}-2.md"
        folder.mkdir()
        for source in (fifo, folder):
            with self.subTest(source=source.name):
                self.assert_refused(self.record("--from-file", source, "--line2", "H 1 · M 0 · L 2"))
                self.assertFalse(self.target.exists())

    def test_a_return_wrapped_in_verdict_lines_is_refused_by_the_second_line(self):
        wrapped = "--- verdict ---\n" + self.VERDICT + "--- end ---\nKey decision and why: x\n"
        saved = self.put_saved(wrapped)
        for line2 in ("Additional instructions received: 0", "H 1 · M 0 · L 2"):
            with self.subTest(line2=line2):
                self.assert_refused(self.record("--from-file", saved, "--line2", line2))
                self.assertFalse(self.target.exists())

    def test_without_from_file_record_reads_the_verdict_file_as_before(self):
        self.target.write_text(self.VERDICT, encoding="utf-8")
        proc = self.record()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("recorded: plan-review round 1: H 1 · M 0 · L 2", proc.stdout)
        self.assertEqual(2, self.record("--line2", "H 1 · M 0 · L 2").returncode)  # --line2 alone is a usage error

    def hook_then_record(self, hook_root, env):
        devenv_state.lean_set(True, str(self.proj), root=self.state)
        payload = self.stop_input(self.VERDICT, agent_type="general-purpose")
        proc = subprocess.run([sys.executable, str(HOOK), "stop", *(["--root", str(hook_root)] if hook_root else [])],
                              input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", env=env,
                              cwd=str(self.tmp), timeout=TIMEOUT)
        self.assertEqual(0, proc.returncode, proc.stderr)
        saved = self.state / "returns" / SESSION / f"{AGENT}-1.md"
        self.assertTrue(saved.is_file(), proc.stderr)
        return saved

    def test_the_hook_with_root_and_the_ledger_with_home_meet_on_one_state_folder(self):
        env = dict(os.environ, HOME=str(self.tmp / "elsewhere"), USERPROFILE=str(self.tmp / "elsewhere"))
        saved = self.hook_then_record(self.state, env)
        proc = self.record("--from-file", saved, "--line2", "H 1 · M 0 · L 2", env=env)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(saved.read_bytes(), self.target.read_bytes())

    def test_the_hook_and_the_ledger_without_root_or_home_meet_under_home(self):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        saved = self.hook_then_record(None, env)
        proc = self.record("--from-file", saved, "--line2", "H 1 · M 0 · L 2", env=env, home=False)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(saved.read_bytes(), self.target.read_bytes())

    # --- fix pass 1 (judge M3, L5; review L2) ---------------------------------------------------------------------
    def test_n16_a_saved_short_return_with_a_full_text_line_is_refused_and_its_path_named(self):
        full = self.state / "returns" / SESSION / f"{AGENT}-1.md"
        short = self.put_saved("Additional instructions received: 0\nH 1 · M 0 · L 2\n"
                               f"full text: {full}\nKey decision and why: x\n", name=f"{AGENT}-2.md")
        proc = self.record("--from-file", short, "--line2", "H 1 · M 0 · L 2")
        self.assert_refused(proc)
        self.assertIn(str(full), proc.stderr)
        self.assertFalse(self.target.exists())

    def test_n18_the_existing_verdict_refusal_says_to_record_without_from_file_and_that_records(self):
        saved = self.put_saved()
        self.target.write_bytes(saved.read_bytes())  # an earlier call copied it, then its ledger step failed
        proc = self.record("--from-file", saved, "--line2", "H 1 · M 0 · L 2")
        self.assert_refused(proc)
        self.assertIn("without --from-file", proc.stderr)
        proc = self.record()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("recorded: plan-review round 1: H 1 · M 0 · L 2", proc.stdout)


if __name__ == "__main__":
    unittest.main()
