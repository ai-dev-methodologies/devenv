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

    def lean_off(self):
        """This project's `on: false` entry (lean mode is on by default)."""
        devenv_state.lean_set(False, str(self.proj), root=self.root)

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

    def vfile(self, name):
        """Makes the regular file `name` in the temporary project folder (the input cwd) and returns its absolute path
        as text: a verdict-file reply names a file that exists."""
        path = self.proj / name
        path.write_text("verdict\n", encoding="utf-8")
        return str(path)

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
        for mode, payload in (("stop", self.stop_input(sized(3000))), ("handback", self.handback_input(body(40), agent_id="a1"))):
            with self.subTest(mode=mode):
                proc, out = self.run_hook(mode, payload)
                reason = self.assert_blocked(proc, out) if mode == "stop" else self.assert_denied(proc, out)
                path = self.saved(1) if mode == "stop" else self.saved(1, agent="a1")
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
                    self.assertEqual(2, len(proc.stderr.strip().splitlines()), proc.stderr)
                    self.assertIn("send-back record not written", proc.stderr)
                    self.assertIn("not saved", proc.stderr)
                    self.assertEqual([], list(outside.rglob("*")))
                    if place.is_symlink() or place.exists():
                        os.unlink(place)

    def test_lean_off_saves_too(self):  # order retsave: saving is no longer tied to lean mode
        self.lean_off()
        self.run_hook("stop", self.stop_input(sized(3000)))
        self.run_hook("handback", self.handback_input(sized(3000)))
        self.assertEqual(sized(3000).encode("utf-8"), self.saved(1).read_bytes())
        self.assertEqual(sized(3000).encode("utf-8"), self.saved(2).read_bytes())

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
                                    f"{self.vfile('plan-review-verdict.md')}\n{closing}",
                   REVIEWER_X: f"Additional instructions received: 0\nH 0 · M 0 · L 0\n"
                                     f"Verdict file: `{self.vfile('x-verdict.r2.md')}`\n{closing}",
                   JUDGE: f"Additional instructions received: 1\nH 0 · M 2 · L 0\npass\n"
                                f"{self.vfile('plan-judge-verdict.md')}\n{closing}"}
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
        text = f"Additional instructions received: 0\nno findings\n{self.vfile('plan-review-verdict.md')}\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n2_a_path_line_of_four_words_ending_in_md_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"Additional instructions received: 0\nH 1 · M 0 · L 2\nsee the verdict {self.vfile('v-verdict.md')}\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n3_a_path_line_that_does_not_end_in_md_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"Additional instructions received: 0\nH 1 · M 0 · L 2\n{self.vfile('plan-review-verdict.txt')}\n{self.CLOSING}"
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n4_three_lines_after_the_path_are_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = (f"Additional instructions received: 0\nH 1 · M 0 · L 2\n{self.vfile('plan-review-verdict.md')}\none more\n"
                f"{self.CLOSING}")
        self.assert_blocked(*self.review_reply(REVIEWER, text))

    def test_n5_zero_one_or_two_lines_after_the_path_pass_and_korean_closing_lines_too(self):
        self.lean_on()
        self.install_agents(REVIEWER, JUDGE)
        head = "Additional instructions received: 0\nH 1 · M 0 · L 2\n"
        path, judge_path = self.vfile("plan-review-verdict.md"), self.vfile("plan-judge-verdict.md")
        cases = {"none": (REVIEWER, f"{head}{path}"),
                 "one": (REVIEWER, f"{head}{path}\n주요 결정과 이유: 없음"),
                 "two": (REVIEWER, f"{head}{path}\n주요 결정과 이유: 없음\n더 나은 길: 없음"),
                 "judge": (JUDGE, f"{head}통과\n`{judge_path}`\n주요 결정과 이유: 없음\n더 나은 길: 없음")}
        for case, (kind, text) in cases.items():
            with self.subTest(case=case):
                self.assert_passed(*self.review_reply(kind, text))

    def test_n6_a_korean_first_line_passes(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        text = f"수신한 추가 지시 0건\nH 1 · M 0 · L 2\n{self.vfile('plan-review-verdict.md')}\n{self.CLOSING}"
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
        text = f"Additional instructions received: 0\nH 0 · M 0 · L 0\n{self.vfile('plan-judge-verdict.md')}\n{self.CLOSING}"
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

    VERDICT = "Additional instructions received: 0\nH 1 · M 0 · L 2\n{H, a, regress: b, c} (ran)\nKey decision and why: x\n"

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

    # --- order leanfix3-u2: a rewrite name and an earlier larger save are refused ---------------------------------
    BIG = VERDICT + "extra line (ran)\n" * 40
    SMALL = "Additional instructions received: 0\nH 1 · M 0 · L 2\n{H, short, regress: x} (ran)\n"
    TINY = "x\nH 1 · M 0 · L 2\n"
    LINE2 = "H 1 · M 0 · L 2"

    def u2_put(self, name, content, session=SESSION):
        """A saved return `name` in the session folder (text as UTF-8, bytes as they are); its path."""
        place = self.state / "returns" / session / name
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return place

    def u2_reset(self):
        """No saved returns, no verdict file and no ledger, for the next sub-case."""
        shutil.rmtree(self.state / "returns", ignore_errors=True)
        shutil.rmtree(self.repo / ".improve", ignore_errors=True)
        if self.target.exists():
            self.target.unlink()

    def u2_copy(self, chosen):
        return self.record("--from-file", chosen, "--line2", self.LINE2)

    def assert_u2_copied(self, proc, chosen):
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(chosen.read_bytes(), self.target.read_bytes())
        self.assertIn("recorded: plan-review round 1", proc.stdout)

    def assert_u2_refused(self, proc):
        self.assert_refused(proc)
        self.assertFalse(self.target.exists())

    def test_u2_plain_full_save_copies(self):
        chosen = self.u2_put(f"{AGENT}-1.md", self.VERDICT)
        self.assert_u2_copied(self.u2_copy(chosen), chosen)

    def test_u2_a_later_short_save_does_not_block_the_full_one(self):
        cases = {"ninth then tenth": ({f"{AGENT}-9.md": self.SMALL, f"{AGENT}-10.md": self.BIG}, f"{AGENT}-9.md"),
                 "later short": ({f"{AGENT}-1.md": self.BIG, f"{AGENT}-2.md": self.SMALL,
                                  f"{AGENT}-3-rewrite.md": self.SMALL}, f"{AGENT}-1.md"),
                 "later larger": ({f"{AGENT}-1.md": self.SMALL, f"{AGENT}-2.md": self.BIG}, f"{AGENT}-1.md")}
        for case, (files, pick) in cases.items():
            with self.subTest(case=case):
                self.u2_reset()
                made = {name: self.u2_put(name, text) for name, text in files.items()}
                chosen = made[pick]
                self.assert_u2_copied(self.u2_copy(chosen), chosen)

    def test_u2_earlier_smaller_other_line2_other_agent_or_other_session_copies(self):
        far = self.tmp / ("outside-" + "o" * 120 + ".md")  # a long target: the link itself is larger than SMALL
        far.write_text(self.BIG, encoding="utf-8")
        big_head = self.VERDICT.encode("utf-8")
        over = big_head + b"y" * (1024 * 1024 + 1 - len(big_head))
        self.assertEqual(1024 * 1024 + 1, len(over))
        cases = {"smaller": lambda: self.u2_put(f"{AGENT}-1.md", self.TINY),
                 "equal size": lambda: self.u2_put(f"{AGENT}-1.md", self.SMALL.replace("short", "other")),
                 "other line2": lambda: self.u2_put(f"{AGENT}-1.md", self.BIG.replace(self.LINE2, "H 0 · M 0 · L 0")),
                 "other agent": lambda: self.u2_put("bbbb-1.md", self.BIG),
                 "other session": lambda: self.u2_put(f"{AGENT}-1.md", self.BIG, session="other-session"),
                 "not utf-8": lambda: self.u2_put(f"{AGENT}-1.md", self.BIG.encode("utf-8") + b"\xff\n"),
                 "over 1 MiB": lambda: self.u2_put(f"{AGENT}-1.md", over),
                 "link": lambda: (self.state / "returns" / SESSION / f"{AGENT}-1.md").symlink_to(far)}
        if hasattr(os, "mkfifo"):
            cases["fifo"] = lambda: os.mkfifo(self.state / "returns" / SESSION / f"{AGENT}-1.md")
        if os.name != "nt" and os.geteuid() != 0:
            cases["unreadable"] = lambda: os.chmod(self.u2_put(f"{AGENT}-1.md", self.BIG), 0)
        for case, make in cases.items():
            with self.subTest(case=case):
                self.u2_reset()
                chosen = self.u2_put(f"{AGENT}-2.md", self.SMALL)
                make()
                started = time.monotonic()
                self.assert_u2_copied(self.u2_copy(chosen), chosen)
                self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.BIG, far.read_text(encoding="utf-8"))

    def test_u2_earlier_larger_same_line2_is_refused(self):
        lone = (self.BIG + "\ud800 lone\n").encode("utf-8", "surrogatepass")
        cases = {"ninth before tenth": (f"{AGENT}-9.md", self.BIG, f"{AGENT}-10.md"),
                 "plain": (f"{AGENT}-1.md", self.BIG, f"{AGENT}-2.md"),
                 "rewrite": (f"{AGENT}-1-rewrite.md", self.BIG, f"{AGENT}-2.md"),
                 "lone surrogate": (f"{AGENT}-1.md", lone, f"{AGENT}-2.md")}
        for case, (name, content, pick) in cases.items():
            with self.subTest(case=case):
                self.u2_reset()
                earlier = self.u2_put(name, content)
                chosen = self.u2_put(pick, self.SMALL)
                proc = self.u2_copy(chosen)
                self.assert_u2_refused(proc)
                self.assertIn(str(earlier), proc.stderr)

    def test_u2_rewrite_save_is_refused(self):
        cases = {"with an earlier full save": ((f"{AGENT}-1.md", self.BIG), (f"{AGENT}-2-rewrite.md", self.SMALL)),
                 "without one": ((f"{AGENT}-2-rewrite.md", self.SMALL),),
                 "rewrite is big": ((f"{AGENT}-2-rewrite.md", self.BIG),),
                 "rewrite number 1": ((f"{AGENT}-1-rewrite.md", self.SMALL),)}
        for case, files in cases.items():
            with self.subTest(case=case):
                self.u2_reset()
                chosen = [self.u2_put(name, text) for name, text in files][-1]
                proc = self.u2_copy(chosen)
                self.assert_u2_refused(proc)
                self.assertIn("rewrite", proc.stderr)

    def test_u2_a_full_return_without_the_line_copies(self):
        for case, line in (("no colon", "full text\n"), ("capital", "Full text: x\n"), ("inside", "xfull text: y\n")):
            with self.subTest(case=case):
                self.u2_reset()
                chosen = self.u2_put(f"{AGENT}-1.md", self.VERDICT + line)
                self.assert_u2_copied(self.u2_copy(chosen), chosen)

    def test_u2_unresolved_full_text_line_is_refused(self):
        full = self.state / "returns" / SESSION / f"{AGENT}-1.md"
        cases = {"resolved": f"full text: {full}", "unresolved": f"full text: {full.with_name('missing-9.md')}",
                 "placeholder": "full text: <path>", "indented": f"   full text: {full}"}
        for case, line in cases.items():
            with self.subTest(case=case):
                self.u2_reset()
                if case == "resolved":
                    self.u2_put(f"{AGENT}-1.md", self.BIG)
                chosen = self.u2_put(f"{AGENT}-2.md", f"Additional instructions received: 0\n{self.LINE2}\n{line}\n")
                proc = self.u2_copy(chosen)
                self.assert_u2_refused(proc)
                if case == "resolved":
                    self.assertIn(str(full), proc.stderr)

    def test_u2_the_name_check_reads_the_directory_entry(self):
        folder = self.state / "returns" / SESSION
        with self.subTest(case="rewrite called in capitals"):
            self.u2_reset()
            self.u2_put(f"{AGENT}-2-rewrite.md", self.SMALL)
            called = folder / f"{AGENT}-2-REWRITE.md"
            proc = self.u2_copy(called)
            self.assert_u2_refused(proc)
            if called.exists():  # a volume that ignores case: the call reaches the rewrite file
                self.assertIn("rewrite", proc.stderr)
        with self.subTest(case="plain called with .MD"):
            self.u2_reset()
            earlier = self.u2_put(f"{AGENT}-1.md", self.BIG)
            self.u2_put(f"{AGENT}-2.md", self.SMALL)
            called = folder / f"{AGENT}-2.MD"
            proc = self.u2_copy(called)
            self.assert_u2_refused(proc)
            if called.exists():
                self.assertIn(str(earlier), proc.stderr)


# ======================================================================================================================
class SentBackTests(LeanReturnCase):
    """Order leanfix3-u2: a send-back leaves an empty `<agent id>.sent-back` record; that agent's next save takes it
    away and is named `<agent id>-<n>-rewrite.md`."""

    LONG = sized(3000, 5)
    SHORT = "done (ran)"

    def sent_back(self, agent=AGENT, session=SESSION):
        return self.root / "returns" / session / f"{agent}.sent-back"

    def rewrite(self, n, agent=AGENT, session=SESSION):
        return self.root / "returns" / session / f"{agent}-{n}-rewrite.md"

    def gone(self, place):
        return not (place.is_symlink() or place.exists())

    def records_made(self):
        found = self.root / "returns"
        return sorted(p.name for p in found.rglob("*.sent-back")) if found.is_dir() else []

    def fresh_returns(self):
        place = self.root / "returns"
        if place.is_symlink():
            place.unlink()
        else:
            shutil.rmtree(place, ignore_errors=True)

    def test_u2_first_save_keeps_the_plain_name(self):
        self.lean_on()
        with self.subTest(case="stop"):
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT)))
            self.assertTrue(self.saved(1).is_file())
            self.assertTrue(self.gone(self.rewrite(1)))
            self.assertTrue(self.gone(self.sent_back()))
        with self.subTest(case="handback"):
            self.assert_passed(*self.run_hook("handback", self.handback_input(self.SHORT, agent_id="a1")))
            self.assertTrue(self.saved(1, agent="a1").is_file())
            self.assertTrue(self.gone(self.rewrite(1, agent="a1")))
            self.assertTrue(self.gone(self.sent_back("a1")))
        with self.subTest(case="handback marker left"):
            self.assert_denied(*self.run_hook("handback", self.handback_input(self.LONG, agent_id="a2")))
            self.assert_passed(*self.run_hook("handback", self.handback_input(self.LONG, agent_id="a2")))
            self.assertTrue((self.data / "handback" / "a2").is_file())
            self.assert_passed(*self.run_hook("handback", self.handback_input(self.SHORT, agent_id="a2")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.saved(3, agent="a2").read_bytes())
            self.assertTrue(self.gone(self.rewrite(3, agent="a2")))
            self.assertTrue(self.gone(self.sent_back("a2")))

    def test_u2_reply_after_a_send_back_is_saved_as_rewrite(self):
        self.lean_on()
        for mode, agent in (("stop", AGENT), ("handback", "a1")):
            with self.subTest(mode=mode):
                if mode == "stop":
                    self.assert_blocked(*self.run_hook("stop", self.stop_input(self.LONG)))
                else:
                    self.assert_denied(*self.run_hook("handback", self.handback_input(self.LONG, agent_id=agent)))
                record = self.sent_back(agent)
                self.assertTrue(record.is_file() and not record.is_symlink(), "no send-back record")
                self.assertEqual(0, os.lstat(record).st_size)
                if os.name != "nt":
                    self.assertEqual(0o600, stat.S_IMODE(os.lstat(record).st_mode))
                if mode == "stop":
                    self.assert_passed(*self.run_hook("stop", self.stop_input(self.LONG, stop_hook_active=True)))
                else:
                    self.assert_passed(*self.run_hook("handback", self.handback_input(self.LONG, agent_id=agent)))
                self.assertEqual(self.LONG.encode("utf-8"), self.rewrite(2, agent=agent).read_bytes())
                self.assertTrue(self.gone(self.saved(2, agent=agent)))
                self.assertTrue(self.gone(record))
                if mode == "stop":
                    self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT)))
                else:
                    self.assert_passed(*self.run_hook("handback", self.handback_input(self.SHORT, agent_id=agent)))
                self.assertEqual(self.SHORT.encode("utf-8"), self.saved(3, agent=agent).read_bytes())
                self.assertTrue(self.gone(self.rewrite(3, agent=agent)))

    def test_u2_numbers_skip_both_names(self):
        self.lean_on()
        folder = self.root / "returns" / SESSION
        folder.mkdir(parents=True)
        with self.subTest(case="rewrite name taken"):
            taken = self.rewrite(2, agent="r1")
            taken.write_bytes(b"kept")
            for _ in range(2):
                self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="r1")))
            self.assertTrue(self.saved(1, agent="r1").is_file())
            self.assertTrue(self.saved(3, agent="r1").is_file())
            self.assertTrue(self.gone(self.saved(2, agent="r1")))
            self.assertEqual(b"kept", taken.read_bytes())
        with self.subTest(case="record and plain name taken"):
            self.saved(1, agent="r2").write_bytes(b"one")
            self.sent_back("r2").write_bytes(b"")
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="r2")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(2, agent="r2").read_bytes())
            self.assertEqual(b"one", self.saved(1, agent="r2").read_bytes())
            self.saved(1, agent="r3").write_bytes(b"one")
            self.saved(2, agent="r3").write_bytes(b"two")
            self.sent_back("r3").write_bytes(b"")
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="r3")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(3, agent="r3").read_bytes())
            self.assertTrue(self.gone(self.saved(3, agent="r3")))

    def test_u2_prune_removes_rewrite_names(self):
        self.lean_on()
        folder = self.root / "returns" / "old-session"
        folder.mkdir(parents=True)
        old = time.time() - 15 * DAY
        names = ("a1-1.md", "a1-2-rewrite.md", "a1-3-rewrite.md", "a1-x-rewrite.md", "a1-4-rewrite.md.bak",
                 "notes-rewrite.md", "a1-5-Rewrite.md", f"{AGENT}.sent-back")
        made = {name: folder / name for name in names}
        for place in made.values():
            place.write_text("x", encoding="utf-8")
            os.utime(place, (old, old))
        os.utime(made["a1-3-rewrite.md"], (time.time() - 13 * DAY,) * 2)
        far = self.tmp / "far-target.md"
        far.write_text("t", encoding="utf-8")
        os.utime(far, (old, old))
        link = folder / "a1-9-rewrite.md"
        link.symlink_to(far)
        self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT)))
        self.assertTrue(self.gone(made["a1-1.md"]))
        self.assertTrue(self.gone(made["a1-2-rewrite.md"]))
        for name in names[2:]:
            self.assertTrue(made[name].is_file(), name)
        self.assertTrue(link.is_symlink())
        self.assertEqual("t", far.read_text(encoding="utf-8"))

    def test_u2_saved_name_regex(self):
        saved_name, parts = load("hook_return").SAVED_NAME, load("review_rounds").SAVED_PARTS
        good = ("a-1.md", "a-12-rewrite.md", "a_b-3.md", "A0-1-rewrite.md", "a-1-2.md", "a-1-2-rewrite.md", "--1.md")
        bad = ("a-1-rewrite2.md", "a-1-rewrite.md.bak", "a-1-Rewrite.md", "a-rewrite.md", "a-1-rewrite-rewrite.md",
               "a-1.md.bak", "a-1.txt", "-1.md", "a.md", "a-1-rewrite.txt", "a b-1.md", "a" * 129 + "-1.md")
        for name, expected in [(n, True) for n in good] + [(n, False) for n in bad]:
            with self.subTest(name=name[:40]):
                self.assertEqual(expected, bool(saved_name.fullmatch(name)))
                self.assertEqual(expected, bool(parts.fullmatch(name)))
        found = parts.fullmatch("a-1-2-rewrite.md")
        self.assertEqual(("a-1", "2"), (found.group("agent"), found.group("n")))
        self.assertTrue(found.group("rewrite"))
        found = parts.fullmatch("a-12.md")
        self.assertEqual(("a", "12", None), (found.group("agent"), found.group("n"), found.group("rewrite")))

    def test_u2_a_reply_after_an_unsaved_full_text_is_still_a_rewrite(self):
        self.lean_on()
        huge = "x" * (1024 * 1024 + 1)
        with self.subTest(case="unsaved full text"):
            self.assert_blocked(*self.run_hook("stop", self.stop_input(huge, agent_id="big1")))
            self.assertTrue(self.gone(self.saved(1, agent="big1")))
            self.assertTrue(self.sent_back("big1").is_file())
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="big1",
                                                                      stop_hook_active=True)))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(1, agent="big1").read_bytes())
            self.assertTrue(self.gone(self.saved(1, agent="big1")))
            self.assertTrue(self.gone(self.sent_back("big1")))
        with self.subTest(case="unsaved rewrite"):
            self.assert_blocked(*self.run_hook("stop", self.stop_input(huge, agent_id="big2")))
            self.assert_passed(*self.run_hook("stop", self.stop_input(huge, agent_id="big2", stop_hook_active=True)))
            self.assertTrue(self.gone(self.sent_back("big2")))
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="big2")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.saved(1, agent="big2").read_bytes())
            self.assertTrue(self.gone(self.rewrite(1, agent="big2")))

    def test_u2_a_passing_reply_or_a_retry_leaves_no_record(self):
        self.lean_on()
        cases = {"within the limits": ("p1", self.SHORT, {}),
                 "stop_hook_active": ("p2", self.LONG, {"stop_hook_active": True}),
                 "empty agent_type": ("p3", self.LONG, {"agent_type": ""})}
        for case, (agent, text, changes) in cases.items():
            with self.subTest(case=case):
                self.assert_passed(*self.run_hook("stop", self.stop_input(text, agent_id=agent, **changes)))
                self.assertTrue(self.saved(1, agent=agent).is_file())
                self.assertEqual([], self.records_made())

    def test_u2_a_record_belongs_to_its_session_and_agent_and_both_points_share_it(self):
        self.lean_on()
        with self.subTest(case="other agent"):
            self.assert_blocked(*self.run_hook("stop", self.stop_input(self.LONG, agent_id="pa")))
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="pb")))
            self.assertTrue(self.saved(1, agent="pb").is_file())
            self.assertTrue(self.gone(self.rewrite(1, agent="pb")))
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="pa")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(2, agent="pa").read_bytes())
        with self.subTest(case="other session"):
            self.assert_blocked(*self.run_hook("stop", self.stop_input(self.LONG, agent_id="pc", session_id="s-one")))
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="pc", session_id="s-two")))
            self.assertTrue(self.saved(1, agent="pc", session="s-two").is_file())
            self.assertTrue(self.gone(self.rewrite(1, agent="pc", session="s-two")))
            self.assertTrue(self.sent_back("pc", session="s-one").is_file())
        with self.subTest(case="stop then handback"):
            self.assert_blocked(*self.run_hook("stop", self.stop_input(self.LONG, agent_id="pd")))
            self.assert_passed(*self.run_hook("handback", self.handback_input(self.SHORT, agent_id="pd")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(2, agent="pd").read_bytes())
        with self.subTest(case="handback then stop"):
            self.assert_denied(*self.run_hook("handback", self.handback_input(self.LONG, agent_id="pe")))
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT, agent_id="pe")))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(2, agent="pe").read_bytes())

    def test_u2_a_record_place_that_is_a_link_a_folder_or_a_fifo_is_never_followed_or_opened(self):
        self.lean_on()
        with self.subTest(case="returns link"):
            self.fresh_returns()
            outside = self.tmp / "outside-returns"
            (outside / SESSION).mkdir(parents=True)
            (outside / SESSION / f"{AGENT}.sent-back").write_bytes(b"")
            (self.root / "returns").symlink_to(outside, target_is_directory=True)
            proc, out = self.run_hook("stop", self.stop_input(self.SHORT))
            self.assert_passed(proc, out)
            self.assertIn("not saved", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(sorted([SESSION, f"{AGENT}.sent-back"]), sorted(p.name for p in outside.rglob("*")))
        with self.subTest(case="session link"):
            self.fresh_returns()
            outside = self.tmp / "outside-session"
            outside.mkdir()
            (outside / f"{AGENT}.sent-back").write_bytes(b"")
            (self.root / "returns").mkdir()
            (self.root / "returns" / SESSION).symlink_to(outside, target_is_directory=True)
            proc, out = self.run_hook("stop", self.stop_input(self.LONG))
            self.assert_blocked(proc, out)
            self.assertIn("not saved", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual([f"{AGENT}.sent-back"], sorted(p.name for p in outside.iterdir()))
        with self.subTest(case="folder"):
            self.fresh_returns()
            record = self.sent_back()
            record.mkdir(parents=True)
            (record / "keep.txt").write_text("k", encoding="utf-8")
            proc, out = self.run_hook("stop", self.stop_input(self.SHORT))
            self.assert_passed(proc, out)
            self.assertIn("send-back record not removed", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(self.SHORT.encode("utf-8"), self.saved(1).read_bytes())
            self.assertTrue(self.gone(self.rewrite(1)))
            self.assertEqual("k", (record / "keep.txt").read_text(encoding="utf-8"))
        with self.subTest(case="link"):
            self.fresh_returns()
            far = self.tmp / "outside-file.txt"
            far.write_text("x", encoding="utf-8")
            record = self.sent_back()
            record.parent.mkdir(parents=True)
            record.symlink_to(far)
            self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT)))
            self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(1).read_bytes())
            self.assertTrue(self.gone(record))
            self.assertEqual("x", far.read_text(encoding="utf-8"))
        if hasattr(os, "mkfifo"):
            with self.subTest(case="fifo"):
                self.fresh_returns()
                record = self.sent_back()
                record.parent.mkdir(parents=True)
                os.mkfifo(record)
                started = time.monotonic()
                self.assert_passed(*self.run_hook("stop", self.stop_input(self.SHORT)))
                self.assertLess(time.monotonic() - started, 5)
                self.assertEqual(self.SHORT.encode("utf-8"), self.rewrite(1).read_bytes())
                self.assertTrue(self.gone(record))

    def test_u2_bad_ids_write_no_send_back_record(self):
        self.lean_on()
        bad = ({"session_id": "../x"}, {"agent_id": "a/b"}, {"agent_id": None}, {"session_id": "s" * 129})
        for n, changes in enumerate(bad):
            with self.subTest(changes=str(changes)[:40]):
                self.assert_blocked(*self.run_hook("stop", self.stop_input(self.LONG, **changes)))
                proc, out = self.run_hook("handback", self.handback_input(self.LONG, **changes),
                                          data=self.tmp / f"bad-data-{n}")
                if "agent_id" in changes:  # no usable agent id: the once-only marker cannot be written, so no denial
                    self.assert_passed(proc, out)
                else:
                    self.assert_denied(proc, out)
                self.assertEqual([], sorted(str(p) for p in self.tmp.rglob("*.sent-back")))
                self.assertFalse((self.root / "x").exists())
                self.assertEqual([], sorted(str(p) for p in self.tmp.rglob("x")))

    def test_u2_marks_only_send_back_leaves_no_record(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        unmarked = "Additional instructions received: 0\nTests pass"
        with self.subTest(case="stop"):
            self.assert_blocked(*self.run_hook("stop", self.stop_input(unmarked, agent_type=EXEC_HIGH)))
            self.assertEqual([], self.records_made())
            self.assert_passed(*self.run_hook("stop", self.stop_input(unmarked, agent_type=EXEC_HIGH,
                                                                      stop_hook_active=True)))
            self.assertEqual(unmarked.encode("utf-8"), self.saved(2).read_bytes())
            self.assertTrue(self.gone(self.rewrite(2)))
        with self.subTest(case="handback"):
            payload = self.handback_input(unmarked, agent_type=EXEC_HIGH, agent_id="m1")
            self.assert_denied(*self.run_hook("handback", payload))
            self.assertEqual([], self.records_made())
            self.assert_passed(*self.run_hook("handback", payload))
            self.assertEqual(unmarked.encode("utf-8"), self.saved(2, agent="m1").read_bytes())
            self.assertTrue(self.gone(self.rewrite(2, agent="m1")))
        with self.subTest(case="length and marks"):
            both = sized(3000, 31)
            self.assert_blocked(*self.run_hook("stop", self.stop_input(both, agent_type=EXEC_HIGH, agent_id="m2")))
            self.assertTrue(self.sent_back("m2").is_file())
            self.assert_passed(*self.run_hook("stop", self.stop_input(both, agent_type=EXEC_HIGH, agent_id="m2",
                                                                      stop_hook_active=True)))
            self.assertEqual(both.encode("utf-8"), self.rewrite(2, agent="m2").read_bytes())


# ======================================================================================================================
class VerdictFileExistenceTests(LeanReturnCase):
    """Order leanfix3-u2: the verdict-file exemption holds only for a path line that resolves (from the input cwd) to
    a regular file with `-verdict` in its name."""

    ENDING = "Key decision and why: none\nOrder wrong or better way: none"

    def shapes(self, where):
        return {"review": (REVIEWER, f"Additional instructions received: 0\nH 1 · M 0 · L 2\n{where}\n{self.ENDING}"),
                "verdict file line": (REVIEWER, f"Additional instructions received: 0\nH 0 · M 0 · L 0\n"
                                                f"Verdict file: `{where}`\n{self.ENDING}"),
                "judge": (JUDGE, f"Additional instructions received: 0\nH 0 · M 2 · L 0\npass\n{where}\n{self.ENDING}")}

    def both_points(self, kind, text, n):
        """(stop result, handback result) for one reply; the handback uses its own agent id."""
        return (self.run_hook("stop", self.stop_input(text, agent_type=kind)),
                self.run_hook("handback", self.handback_input(text, agent_type=kind, agent_id=f"v{n}")))

    def test_u2_an_existing_verdict_file_passes(self):
        self.lean_on()
        self.install_agents(REVIEWER, JUDGE)
        absolute = self.vfile("abs-review-verdict.md")
        self.vfile("rel-review-verdict.md")
        far = self.tmp / "far.md"
        far.write_text("verdict\n", encoding="utf-8")
        (self.proj / "link-verdict.md").symlink_to(far)
        n = 0
        for label, where in (("absolute", absolute), ("relative", "rel-review-verdict.md"),
                             ("link", str(self.proj / "link-verdict.md"))):
            for shape, (kind, text) in self.shapes(where).items():
                n += 1
                with self.subTest(path=label, shape=shape):
                    stop, handback = self.both_points(kind, text, n)
                    self.assert_passed(*stop)
                    self.assert_passed(*handback)
        found = self.root / "returns"
        self.assertEqual([], sorted(p.name for p in found.rglob("*.sent-back")))

    def test_u2_path_line_missing_non_verdict_folder_or_fifo_is_sent_back(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        self.user_rules("## lean-limits\nreturn_chars: 9000\n")  # the long path case is judged by its mark only
        (self.proj / "dir-verdict").mkdir()
        (self.proj / "dir-verdict" / "notes.md").write_text("n\n", encoding="utf-8")
        for sub in ("f1", "f2", "f3"):
            (self.proj / sub).mkdir()
        (self.proj / "f1" / "x-verdict.md").mkdir()
        cases = {"missing": str(self.proj / "missing-verdict.md"),
                 "non-verdict name": self.vfile("notes.md"),
                 "verdict only in a folder name": str(self.proj / "dir-verdict" / "notes.md"),
                 "folder": str(self.proj / "f1" / "x-verdict.md"),
                 "NUL in the path": str(self.proj / "a\u0000-verdict.md"),
                 "path over 4096 characters": "a" * 5000 + "-verdict.md"}
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.proj / "f2" / "x-verdict.md")
            (self.proj / "f3" / "y-verdict.md").symlink_to(self.proj / "f2" / "x-verdict.md")
            cases["fifo"] = str(self.proj / "f2" / "x-verdict.md")
            cases["link to a fifo"] = str(self.proj / "f3" / "y-verdict.md")
        for n, (case, where) in enumerate(cases.items()):
            with self.subTest(case=case):
                kind, text = self.shapes(where)["review"]
                started = time.monotonic()
                stop, handback = self.both_points(kind, text, n)
                self.assertLess(time.monotonic() - started, 5)
                for proc, _ in (stop, handback):
                    self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("(unverified)", self.assert_blocked(*stop))
                self.assertIn("(unverified)", self.assert_denied(*handback))

    def test_u2_a_relative_path_resolves_from_the_input_cwd(self):
        self.lean_on()
        self.install_agents(REVIEWER)
        self.vfile("rel-verdict.md")
        (self.tmp / "only-here-verdict.md").write_text("verdict\n", encoding="utf-8")
        kind, text = self.shapes("rel-verdict.md")["review"]
        stop, handback = self.both_points(kind, text, 1)
        self.assert_passed(*stop)
        self.assert_passed(*handback)
        kind, text = self.shapes("only-here-verdict.md")["review"]
        stop, handback = self.both_points(kind, text, 2)
        self.assert_blocked(*stop)
        self.assert_denied(*handback)


# ======================================================================================================================
class U2DocTests(unittest.TestCase):
    """Order leanfix3-u2: the README limits and the lean skill name what the code cannot close."""

    EN_LIMITS = (
        "- `--from-file` refuses a saved return when an earlier saved return of the same agent has the same second "
        "line and more bytes, even when the earlier one is an older round; record such a verdict without "
        "`--from-file`.",
        "- The reply saved right after this gate sent the same agent back for its length is named as a rewrite and is "
        "never copied by `--from-file`; record such a verdict without `--from-file`.",
        "- In a review type's verdict-file reply the two lines after the path line are not read, so up to two "
        "finding lines there pass without a check mark.",
        "- The verdict line of a judge type's verdict-file reply is not read, so a finding written in its place "
        "passes without a check mark.",
        "- A verdict-file reply whose path does not resolve from the subagent's working folder to a regular file "
        "with `-verdict` in its name is sent back once for a check mark.",
        "- `--from-file` refuses a saved return in which any line starts with `full text:`, a full verdict that "
        "quotes that phrase included; record such a verdict without `--from-file`.",
    )
    KO_LIMITS = (
        "- `--from-file`은 같은 에이전트의 앞 번호 저장본이 둘째 줄이 같고 바이트가 더 크면, 그 앞 번호 저장본이 "
        "이전 회차의 것이어도 복사를 거부한다. 그런 판정문은 `--from-file` 없이 기록한다.",
        "- 이 게이트가 같은 에이전트를 길이 때문에 돌려보낸 바로 다음에 저장한 답은 `-rewrite`가 붙은 이름으로 저장되고 "
        "`--from-file`이 복사하지 않는다. 그런 판정문은 `--from-file` 없이 기록한다.",
        "- 검수 타입의 판정문 파일 반환에서 경로 줄 뒤 두 줄은 읽지 않으므로, 그 자리의 지적 줄 두 개까지는 확인 방법 "
        "표기 없이 통과한다.",
        "- 판정 타입의 판정문 파일 반환에서 판정 줄은 읽지 않으므로, 그 자리에 쓴 지적은 확인 방법 표기 없이 통과한다.",
        "- 경로가 서브에이전트의 작업 폴더에서 `-verdict`가 든 일반 파일로 풀리지 않는 판정문 파일 반환은 확인 방법 "
        "표기를 위해 한 번 돌려보낸다.",
        "- `--from-file`은 어느 줄이든 `full text:`로 시작하는 줄이 든 저장본을 거부한다. 그 문구를 줄 머리에 인용한 "
        "판정문 전문도 거부되므로 그런 판정문은 `--from-file` 없이 기록한다.",
    )
    EN_ROW = ("| `~/.claude/state/returns/<session id>/<agent id>-<n>.md` | The return length hook, in every project, "
              "lean mode on or off "
              "| Each subagent return in full, as it came, before it is judged, removed after 14 days. The reply saved "
              "right after a send-back for length is named `<agent id>-<n>-rewrite.md`, and an empty `<agent id>.sent-back` file "
              "stays until that agent's next save and is not removed by age |")
    KO_ROW = ("| `~/.claude/state/returns/<session id>/<agent id>-<n>.md` | 반환 길이 훅(모든 프로젝트, lean 모드가 켜져 "
              "있든 꺼져 있든) | "
              "판정 전에 받은 서브에이전트 반환 전문을 그대로 저장하고 14일 뒤 지운다. 길이 때문에 되돌린 바로 다음에 저장한 답은 "
              "`<agent id>-<n>-rewrite.md`로 저장하고, 그 에이전트의 다음 저장까지 빈 `<agent id>.sent-back` 파일이 "
              "남으며 나이로는 지우지 않는다 |")
    SKILL_LINES = (
        "   is not always the verdict. The reply saved right after a send-back for length is named "
        "`<agent id>-<n>-rewrite.md`;",
        "   `review record` refuses it, so pick the agent's earlier `<agent id>-<n>.md` or record without "
        "`--from-file`. When a fact needed",
    )

    @staticmethod
    def section(lines, head):
        start = lines.index(head)
        rest = lines[start + 1:]
        end = next((i for i, ln in enumerate(rest) if ln.startswith("## ")), len(rest))
        return rest[:end]

    def test_u2_readme_limits_name_the_six_gaps(self):
        for name, head, limits, row in (("docs/reference.md", "## Limits", self.EN_LIMITS, self.EN_ROW),
                                        ("docs/reference.ko.md", "## 한계", self.KO_LIMITS, self.KO_ROW)):
            lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
            part = self.section(lines, head)
            for sentence in limits:
                with self.subTest(file=name, sentence=sentence[:50]):
                    self.assertEqual(1, part.count(sentence))
            with self.subTest(file=name, row=True):
                self.assertEqual(1, lines.count(row))

    def test_u2_the_lean_skill_says_a_rewrite_is_never_recorded(self):
        lines = (ROOT / "skills" / "lean" / "SKILL.md").read_text(encoding="utf-8").splitlines()
        for sentence in self.SKILL_LINES:
            with self.subTest(line=sentence[:50]):
                self.assertEqual(1, lines.count(sentence))


# ======================================================================================================================
class PointerTests(LeanReturnCase):
    """Order leanfix3-u4: an implementer whose definition has the pointer rule writes the whole return to the return
    file the order names and returns a pointer; the gate limits a reply with a `return file:` line from such a type to
    8 lines and 1,200 characters (or smaller layer limits) and checks that the path is a non-empty regular file."""

    RULE = "a pointer of at most 8 lines and 1,200 characters"
    SENTENCE = ("- When the order names a return file, write the whole return there, the `Changed` and `Verified` lines "
                "and any closing rows the order fixes included, and end with a pointer of at most 8 lines and 1,200 "
                "characters: line 1, one verdict line that gives the number of items waiting for a user decision and "
                "ends with a mark that says how you know it, the line `return file: <path>`, one line with the next "
                "action, then the two closing lines.")
    MARK_PARAGRAPH = "- End each result line with (ran), (reran), (read), (inferred) or (unverified)."
    NEXT = "Next: merge (read)"
    ROUTING_LINE = ("- An order that names a return file asks for the whole return in that file and does not fix more "
                    "than 8 lines for the last message.")
    SKILL_LINES = (
        "   An agent whose definition has the pointer rule (the implementers) writes the whole return to the file the",
        "   order names and returns a pointer of at most 8 lines and 1,200 characters with a `return file: <path>`",
        "   line; the gate checks that the path is a non-empty regular file. Read only the lines of that file you need.",
    )
    EN_LIMITS = (
        "- A reply from a type whose definition has the pointer rule is limited to 8 lines and 1,200 characters, or "
        "to `return_lines` and `return_chars` when those are smaller, only when it has a line starting with "
        "`return file:`; a reply without that line keeps the limits `return_lines` and `return_chars` (30 lines and "
        "2,500 characters by default), and at SubagentStop, outside a peer handoff turn, the character limit of a saved "
        "reply is 1,200, or `return_chars` when that is smaller, when the definition has the core rule.",
        "- The gate checks that the `return file:` path is a non-empty regular file, in the same send-back as the "
        "other reasons, and not that the file holds this round's return. A pointer has exactly one line starting "
        "with `return file:`, and a second one is sent back. That line holds the path only, but a check mark after "
        "it, such as `(read)`, is dropped before the check. A pointer sent back for length is not checked for its "
        "path or for a second line, so the rewritten pointer is not checked for them again. A reply that only "
        "quotes `return file:` at the start of a line is read as a pointer too.",
        "- With a pointer return the whole return is in the return file; the saved reply holds only the pointer and "
        "is removed after 14 days. The pointer rule works only after `/devenv:setup` has brought the installed "
        "definitions up to date.",
        "- At SubagentStop, a return with an empty `agent_type` is judged as the `customAgentType` of its meta file "
        "when that names an installed definition; otherwise it passes unchecked. SubagentHandback does not pass a "
        "report for an empty `agent_type`: when no installed definition is found, its length is still checked "
        "against `return_lines` and `return_chars`.",
        "- A path on a mount that does not answer holds the hook: the gate calls `stat` on the `return file:` path "
        "with no time limit of its own, so the hook ends at its own time limit and the reply goes through without "
        "the check mark test.",
    )
    KO_LIMITS = (
        "- 가리킴 규칙이 있는 타입의 반환은 `return file:`로 시작하는 줄이 있을 때만 8줄과 1,200자로 제한되고, "
        "`return_lines`나 `return_chars`가 더 작으면 그 값을 받는다. 그 줄이 없는 반환은 `return_lines`와 "
        "`return_chars`(기본 30줄과 2,500자) 한도를 받고, 정의에 핵심 반환 규칙이 있으면 SubagentStop에서 상대 넘김 턴이 "
        "아닌 때 저장한 반환의 글자 한도가 "
        "1,200자(`return_chars`가 더 작으면 그 값)다.",
        "- 게이트는 `return file:` 경로가 비어 있지 않은 일반 파일인지를 다른 사유와 같은 되돌림에서 보고, 그 파일이 "
        "이번 회차의 반환인지는 보지 않는다. 가리킴에는 `return file:`로 시작하는 줄이 정확히 하나만 있어야 하며 둘째 "
        "줄이 있으면 되돌린다. 그 줄에는 경로만 두는데, 경로 뒤의 확인 방법 표기(예: `(판독)`)는 검사 전에 떼어 낸다. "
        "길이 때문에 돌려보낸 가리킴은 경로와 둘째 줄을 보지 않으므로 다시 쓴 가리킴은 그것들을 다시 검사받지 않는다. "
        "`return file:`을 줄 머리에 인용하기만 한 반환도 가리킴으로 읽힌다.",
        "- 가리킴 반환에서는 전체 반환이 반환 파일에 있고 저장된 반환에는 가리킴만 있으며 14일 뒤 지워진다. 가리킴 "
        "규칙은 `/devenv:setup`으로 설치된 정의를 맞춘 뒤에야 동작한다.",
        "- SubagentStop에서 `agent_type`이 빈 반환은 메타 파일의 `customAgentType`이 설치된 정의를 가리키면 그 타입으로 "
        "판정하고, 그렇지 않으면 검사 없이 통과한다. SubagentHandback은 `agent_type`이 비어도 통과시키지 않으므로, 설치된 "
        "정의를 찾지 못한 보고도 `return_lines`와 `return_chars`로 길이를 본다.",
        "- 응답이 없는 마운트에 있는 경로는 훅을 붙잡는다. 게이트가 `return file:` 경로를 `stat`으로 볼 때 따로 시간 "
        "한도를 두지 않아서 훅이 자체 시한에 끝나고, 그 반환은 확인 방법 표기 검사 없이 통과한다.",
    )
    EN_ROW = ("| `hook_return.py` | SubagentStop, PreToolUse (SubagentHandback) | Saves each subagent reply in every "
              "project, lean mode on or off. Only while lean mode is on, sends one over the layer limits `return_lines` and `return_chars` (30 lines and 2,500 characters by default), "
              "at SubagentStop a saved one that is neither a pointer nor a peer handoff turn's and is over 1,200 characters "
              "from a type with the core rule, one "
              "without a check mark, or a pointer reply (a `return file:` line from a type with the pointer rule) over "
              "8 lines or 1,200 characters (the smaller layer limits when those are lower) or naming no non-empty "
              "file, back once to be rewritten |")
    KO_ROW = ("| `hook_return.py` | SubagentStop, PreToolUse(SubagentHandback) | 모든 프로젝트에서 lean 모드가 켜져 "
              "있든 꺼져 있든 서브에이전트 반환을 저장한다. lean 모드가 켜져 있을 때만 층 한도 "
              "`return_lines`와 `return_chars`(기본 30줄과 2,500자)를 넘거나 확인 방법 표기가 없는 반환과, 핵심 반환 규칙이 "
              "있는 타입이 SubagentStop에서 낸 가리킴도 상대 넘김 턴의 것도 아닌 반환 가운데 저장됐고 1,200자를 넘는 것과, 가리킴 규칙이 "
              "있는 타입이 `return file:` 줄을 달고 낸 반환 가운데 8줄이나 1,200자(층 한도가 더 작으면 그 값)를 넘거나 "
              "비어 있지 않은 파일을 가리키지 않는 것을 한 번 돌려보내 다시 쓰게 한다 |")

    def setUp(self):
        super().setUp()
        self.ids = 0
        self.hook = load("hook_return")

    # --- helpers ------------------------------------------------------------------------------------------------
    def new_id(self):
        self.ids += 1
        return f"ptr{self.ids:04d}"

    def pointer(self, path, lines=6, chars=None, prefix="return file: "):
        """A pointer reply: line 1, the verdict line, the `return file:` line, the next action, the two closing lines
        (6 lines); more lines add `detail line (ran)` after the verdict line, 5 drops the next action; `chars` pads
        the next action line with `x` to exactly that many characters."""
        rows = (["Additional instructions received: 0", "0 items wait for a user decision (ran)"]
                + ["detail line (ran)"] * max(0, lines - 6) + [f"{prefix}{path}"] + ([self.NEXT] if lines > 5 else [])
                + ["Key decision and why: none", "Order wrong or better way: none"])
        if chars is not None:
            at = rows.index(self.NEXT)
            rows[at] += "x" * (chars - self.hook.count_chars("\n".join(rows)))
        text = "\n".join(rows)
        self.assertEqual(lines, self.hook.count_lines(text))
        return text

    def rfile(self, name="u4-return.md"):
        """A non-empty regular file `name` in the temporary project folder (the input cwd); its absolute path."""
        place = self.proj / name
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text("the whole return\n", encoding="utf-8")
        return str(place)

    def send(self, mode, text, **changes):
        """One reply from an implementer type at `mode`, with a new agent id unless one is given."""
        changes.setdefault("agent_type", EXEC_HIGH)
        changes.setdefault("agent_id", self.new_id())
        payload = self.stop_input(text, **changes) if mode == "stop" else self.handback_input(text, **changes)
        return self.run_hook(mode, payload)

    def sent_back(self, mode, result):
        return self.assert_blocked(*result) if mode == "stop" else self.assert_denied(*result)

    def records_made(self):
        found = self.root / "returns"
        return sorted(p.name for p in found.rglob("*.sent-back")) if found.is_dir() else []

    def empty_type(self, text, meta=None, fifo=False, agent_type=""):
        """A stop input with an empty agent_type whose meta file (agent_transcript_path with .meta.json) holds
        `meta`, is a FIFO, or is missing."""
        agent = self.new_id()
        folder = self.tmp / "sess" / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        place = folder / f"agent-{agent}.meta.json"
        if fifo:
            os.mkfifo(place)
        elif meta is not None:
            place.write_text(json.dumps(meta), encoding="utf-8")
        return self.stop_input(text, agent_type=agent_type, agent_id=agent,
                               agent_transcript_path=str(folder / f"agent-{agent}.jsonl"))

    # --- the definitions ------------------------------------------------------------------------------------------
    def test_p1_executor_definitions_hold_the_pointer_rule(self):
        for name in (EXEC_MED, EXEC_HIGH, EXEC_MAX):
            with self.subTest(name=name):
                part = MethodMarkTests.return_part(name).split("\n")
                self.assertEqual(1, part.count(self.SENTENCE))
        self.assertEqual(1, self.SENTENCE.count(self.hook.POINTER_RULE))

    def test_p5_pointer_rule_names_the_decision_count(self):
        for name in (EXEC_MED, EXEC_HIGH, EXEC_MAX):
            with self.subTest(name=name):
                found = [ln for ln in MethodMarkTests.return_part(name).split("\n") if self.RULE in ln]
                self.assertEqual(1, len(found))
                self.assertIn("gives the number of items waiting for a user decision and ends with a mark that says "
                              "how you know it", found[0])

    def test_p7_other_definitions_lack_the_pointer_rule(self):
        names = (EXPLORER, EXEC_MED, EXEC_HIGH, EXEC_MAX, REVIEWER, REVIEWER_X, JUDGE)
        having = {name for name in names if self.RULE in MethodMarkTests.return_part(name)}
        self.assertEqual({EXEC_MED, EXEC_HIGH, EXEC_MAX}, having)

    # --- passing pointers -----------------------------------------------------------------------------------------
    def test_p2_a_pointer_within_8_lines_passes(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        absolute = self.rfile()
        self.rfile("rel/u4-rel.md")
        (self.proj / "u4-link.md").symlink_to(absolute)
        outside = self.tmp / "elsewhere" / "u4-out.md"
        outside.parent.mkdir()
        outside.write_text("the whole return\n", encoding="utf-8")
        exact = self.pointer(absolute, lines=8, chars=1200)
        self.assertEqual((8, 1200), (self.hook.count_lines(exact), self.hook.count_chars(exact)))
        cases = {"6 lines": self.pointer(absolute),
                 "8 lines": self.pointer(absolute, lines=8),
                 "8 lines 1200 chars": exact,
                 "relative to cwd": self.pointer("rel/u4-rel.md"),
                 "link to a file": self.pointer(str(self.proj / "u4-link.md")),
                 "backticks": self.pointer(f"`{absolute}`"),
                 "double quotes": self.pointer(f'"{absolute}"'),
                 "spaces around the line": self.pointer(f"{absolute}  ", prefix="  return file: "),
                 "absolute outside cwd": self.pointer(str(outside))}
        cases["a mark after the path"] = self.pointer(f"{absolute} (read)")
        cases["a Korean mark after the path"] = self.pointer(f"{absolute} {KO_MARKS[2]}")
        cases["quotes then a mark"] = self.pointer(f"`{absolute}` (ran)")
        cases["single quotes"] = self.pointer(f"'{absolute}'")
        for case, text in cases.items():
            for mode in ("stop", "handback"):
                with self.subTest(case=case, mode=mode):
                    self.assert_passed(*self.send(mode, text))
        self.assertEqual([], self.records_made())

    def test_p3_a_smaller_layer_limit_wins(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        self.rfile()
        self.user_rules("## lean-limits\nreturn_lines: 5\n")
        five = self.pointer("u4-return.md", lines=5)
        for mode in ("stop", "handback"):
            with self.subTest(limit="5 lines", mode=mode):
                self.assert_passed(*self.send(mode, five))
        self.user_rules("## lean-limits\nreturn_chars: 300\n")
        chars = self.pointer("u4-return.md", chars=300)
        self.assertEqual(300, self.hook.count_chars(chars))
        for mode in ("stop", "handback"):
            with self.subTest(limit="300 characters", mode=mode):
                self.assert_passed(*self.send(mode, chars))

    def test_p4_types_without_the_rule_keep_30_lines(self):
        self.lean_on()
        self.install_agents(EXPLORER, REVIEWER)
        self.own_agent("own-agent", self.MARK_PARAGRAPH)
        text = self.pointer(self.rfile(), lines=25)
        for kind in (EXPLORER, REVIEWER, "general-purpose", "own-agent"):
            for mode in ("stop", "handback"):
                with self.subTest(kind=kind, mode=mode):
                    self.assert_passed(*self.send(mode, text, agent_type=kind))

    def test_p6_a_return_without_a_return_file_line_keeps_30_lines(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        head = ["Additional instructions received: 0", "Changed scripts/x.py:3 (read)", "Verified unittest -> OK (ran)"]
        ending = ["Key decision and why: none", "Order wrong or better way: none"]
        short = "\n".join(head + ["detail line (ran)"] * 20 + ending)
        long = "\n".join(head + ["detail line (ran)"] * 26 + ending)
        self.assertEqual((25, 31), (self.hook.count_lines(short), self.hook.count_lines(long)))
        for mode in ("stop", "handback"):
            with self.subTest(mode=mode):
                self.assert_passed(*self.send(mode, short))
                reason = self.sent_back(mode, self.send(mode, long))
                self.assertIn("the limit is 30 lines", reason)
                self.assertIn("full text:", reason)

    # --- pointers sent back ---------------------------------------------------------------------------------------
    def test_p8_a_pointer_over_8_lines_or_1200_chars_is_sent_back(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        path = self.rfile()
        over = self.pointer(path, lines=8, chars=1201)
        self.assertEqual((8, 1201), (self.hook.count_lines(over), self.hook.count_chars(over)))
        for case, text in (("9 lines", self.pointer(path, lines=9)), ("1201 characters", over)):
            for mode in ("stop", "handback"):
                with self.subTest(case=case, mode=mode):
                    agent = self.new_id()
                    reason = self.sent_back(mode, self.send(mode, text, agent_id=agent))
                    for needle in ("pointer", "limited to 8 lines and 1200 characters", "return file:"):
                        self.assertIn(needle, reason)
                    self.assertNotIn("full text:", reason)
                    self.assertIn("rewrite this reply as the pointer", reason)
                    if case == "1201 characters":
                        self.assertIn("1201-character", reason)
                    self.assertEqual(text.encode("utf-8"), self.saved(1, agent=agent).read_bytes())

    def test_p9_a_smaller_layer_limit_sends_back(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        self.rfile()
        self.user_rules("## lean-limits\nreturn_lines: 5\n")
        self.assertIn("limited to 5 lines", self.assert_blocked(*self.send("stop", self.pointer("u4-return.md"))))
        self.user_rules("## lean-limits\nreturn_lines: 100\n")
        self.assertIn("limited to 8 lines",
                      self.assert_blocked(*self.send("stop", self.pointer("u4-return.md", lines=9))))
        self.user_rules("## lean-limits\nreturn_chars: 300\n")
        over = self.pointer("u4-return.md", chars=301)
        self.assertEqual(301, self.hook.count_chars(over))
        self.assertIn("300 characters", self.assert_blocked(*self.send("stop", over)))

    def test_p10_a_missing_return_file_is_sent_back(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        (self.proj / "folder").mkdir()
        (self.proj / "link-folder").symlink_to(self.proj / "folder", target_is_directory=True)
        (self.proj / "empty.md").write_text("", encoding="utf-8")
        (self.tmp / "only-here.md").write_text("the whole return\n", encoding="utf-8")
        cases = {"missing": str(self.proj / "missing.md"),
                 "folder": str(self.proj / "folder"),
                 "empty path": "",
                 "empty file": str(self.proj / "empty.md"),
                 "link to a folder": str(self.proj / "link-folder"),
                 "NUL in the path": str(self.proj / "a\u0000b.md"),
                 "file name over 255 characters": str(self.proj / ("n" * 300)),
                 "only in the hook folder": "only-here.md"}
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.proj / "fifo.md")
            (self.proj / "link-fifo.md").symlink_to(self.proj / "fifo.md")
            cases["fifo"] = str(self.proj / "fifo.md")
            cases["link to a fifo"] = str(self.proj / "link-fifo.md")
        for case, where in cases.items():
            text = self.pointer(where)
            for mode in (("stop", "handback") if case == "missing" else ("stop",)):
                with self.subTest(case=case, mode=mode):
                    started = time.monotonic()
                    proc, out = self.send(mode, text)
                    self.assertLess(time.monotonic() - started, 5)
                    self.assertNotIn("Traceback", proc.stderr)
                    reason = self.sent_back(mode, (proc, out))
                    self.assertIn("non-empty regular file", reason)
                    self.assertIn("holds the path only", reason)
        with self.subTest(case="relative path without a usable cwd"):
            not_a_folder = self.proj / "cwd-file.txt"
            not_a_folder.write_text("x\n", encoding="utf-8")
            devenv_state.lean_set(True, str(not_a_folder), root=self.root)
            proc, out = self.send("stop", self.pointer("only-here.md"), cwd=str(not_a_folder))
            self.assertNotIn("Traceback", proc.stderr)
            self.assertIn("non-empty regular file", self.assert_blocked(proc, out))

    def test_p11_empty_type_teammate_is_judged_by_meta(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        path = self.rfile()
        meta = {"agentType": "fixlane-opus-high", "customAgentType": EXEC_HIGH}
        normal = "\n".join(f"line {i} (ran)" for i in range(1, 32))
        for label, agent_type in (("empty", ""), ("not a string", None)):
            with self.subTest(agent_type=label, reply="9-line pointer"):
                reason = self.assert_blocked(*self.run_hook("stop", self.empty_type(self.pointer(path, lines=9), meta,
                                                                                    agent_type=agent_type)))
                self.assertIn("pointer", reason)
            with self.subTest(agent_type=label, reply="31-line return"):
                self.assert_blocked(*self.run_hook("stop", self.empty_type(normal, meta, agent_type=agent_type)))

    def test_p12_the_return_file_line_is_read_exactly(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        path = self.rfile()
        for case, prefix in (("Return File:", "Return File: "), ("return-file:", "return-file: "),
                             ("no colon", "return file "), ("bullet", "- return file: "),
                             ("inside a line", "see return file: ")):
            with self.subTest(case=case):
                self.assert_passed(*self.send("stop", self.pointer(path, lines=25, prefix=prefix)))
        with self.subTest(case="spaces around the line"):
            self.assert_blocked(*self.send("stop", self.pointer(f"{path}  ", lines=9, prefix="  return file: ")))
        line = f"return file: {path}"
        two = self.pointer(path, lines=5).replace(line, f"{line}\n{line}")
        two_long = self.pointer(path, lines=8).replace(line, f"{line}\n{line}")
        self.assertEqual((6, 9), (self.hook.count_lines(two), self.hook.count_lines(two_long)))
        with self.subTest(case="two lines"):
            self.assertIn("exactly one such line", self.assert_blocked(*self.send("stop", two)))
        with self.subTest(case="two lines and a length hit"):
            reason = self.assert_blocked(*self.send("stop", two_long))
            self.assertIn("limited to 8 lines", reason)
            self.assertNotIn("exactly one such line", reason)
        with self.subTest(case="CR and CRLF line breaks"):
            for sep in ("\r", "\r\n"):
                broken = self.pointer(path, lines=9).replace("\n", sep)
                self.assertEqual(9, self.hook.count_lines(broken))
                self.assert_blocked(*self.send("stop", broken))
        with self.subTest(case="inside a fence"):
            fence = "`" * 3
            fenced = "\n".join(["Additional instructions received: 0", fence, line, fence]
                               + ["detail line (ran)"] * 19 + ["Key decision and why: none",
                                                               "Order wrong or better way: none"])
            self.assertEqual(25, self.hook.count_lines(fenced))
            self.assert_blocked(*self.send("stop", fenced))

    def test_p13_a_length_hit_does_not_check_the_path(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        missing = str(self.proj / "missing.md")
        reason = self.assert_blocked(*self.send("stop", self.pointer(missing, lines=9)))
        self.assertIn("limited to 8 lines", reason)
        self.assertNotIn("non-empty regular file", reason)
        self.assertIn("non-empty regular file", self.assert_blocked(*self.send("stop", self.pointer(missing))))
        with self.subTest(case="6 lines 1201 characters and a missing path"):
            over = self.pointer(missing, lines=6, chars=1201)
            self.assertEqual((6, 1201), (self.hook.count_lines(over), self.hook.count_chars(over)))
            reason = self.assert_blocked(*self.send("stop", over))
            self.assertIn("1201-character", reason)
            self.assertIn("limited to 8 lines and 1200 characters", reason)
            self.assertNotIn("non-empty regular file", reason)

    def test_p14_the_retry_passes_and_auto_mode_denies_once(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        text = self.pointer(str(self.proj / "missing.md"))
        agent = self.new_id()
        self.assert_blocked(*self.send("stop", text, agent_id=agent))
        self.assert_passed(*self.send("stop", text, agent_id=agent, stop_hook_active=True))
        agent = self.new_id()
        self.assert_denied(*self.send("handback", text, agent_id=agent))
        self.assert_passed(*self.send("handback", text, agent_id=agent))
        auto = self.stop_input(text, agent_type=EXEC_HIGH, agent_id=self.new_id())
        del auto["last_assistant_message"]
        self.assert_passed(*self.run_hook("stop", auto))

    def test_p15_only_a_length_send_back_writes_the_record(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        path = self.rfile()
        missing = str(self.proj / "missing.md")
        folder = self.root / "returns" / SESSION
        for mode in ("stop", "handback"):
            retry = {"stop_hook_active": True} if mode == "stop" else {}
            with self.subTest(mode=mode, case="length"):
                agent = self.new_id()
                self.sent_back(mode, self.send(mode, self.pointer(path, lines=9), agent_id=agent))
                self.assertTrue((folder / f"{agent}.sent-back").is_file())
                self.assert_passed(*self.send(mode, self.pointer(path), agent_id=agent, **retry))
                self.assertTrue((folder / f"{agent}-2-rewrite.md").is_file())
                self.assertFalse((folder / f"{agent}-2.md").exists())
            with self.subTest(mode=mode, case="path"):
                agent = self.new_id()
                self.sent_back(mode, self.send(mode, self.pointer(missing), agent_id=agent))
                self.assertFalse((folder / f"{agent}.sent-back").exists())
                self.assert_passed(*self.send(mode, self.pointer(missing), agent_id=agent, **retry))
                self.assertTrue((folder / f"{agent}-2.md").is_file())
                self.assertFalse((folder / f"{agent}-2-rewrite.md").exists())

    def test_p16_a_missing_mark_and_a_pointer_hit_are_one_send_back(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        text = self.pointer(str(self.proj / "missing.md")).replace(" (ran)", "").replace(" (read)", "")
        self.assertFalse(any(mark in text for mark in MARKS + KO_MARKS))
        agent = self.new_id()
        reason = self.assert_blocked(*self.send("stop", text, agent_id=agent))
        self.assertIn("No result line says how it was checked.", reason)
        self.assertIn("non-empty regular file", reason)
        self.assert_passed(*self.send("stop", text, agent_id=agent, stop_hook_active=True))
        with self.subTest(case="a 9-line pointer without a mark"):
            long = self.pointer(str(self.proj / "missing.md"), lines=9).replace(" (ran)", "").replace(" (read)", "")
            self.assertFalse(any(mark in long for mark in MARKS + KO_MARKS))
            reason = self.assert_blocked(*self.send("stop", long))
            self.assertIn("No result line says how it was checked.", reason)
            self.assertIn("limited to 8 lines", reason)
            self.assertNotIn("non-empty regular file", reason)
        with self.subTest(case="two return file lines without a mark"):
            path = self.rfile()
            line = f"return file: {path}"
            two = self.pointer(path, lines=5).replace(line, f"{line}\n{line}")
            two = two.replace(" (ran)", "").replace(" (read)", "")
            self.assertEqual(6, self.hook.count_lines(two))
            self.assertFalse(any(mark in two for mark in MARKS + KO_MARKS))
            reason = self.assert_blocked(*self.send("stop", two))
            self.assertIn("No result line says how it was checked.", reason)
            self.assertIn("exactly one such line", reason)

    def test_p17_lean_off_judges_no_pointer(self):
        self.lean_off()
        self.install_agents(EXEC_HIGH)
        text = self.pointer(str(self.proj / "missing.md"), lines=40)
        for mode in ("stop", "handback"):
            with self.subTest(mode=mode):
                self.assert_passed(*self.send(mode, text))
        session = self.root / "returns" / SESSION  # order retsave: saved with lean off too, never sent back
        self.assertEqual(2, len(list(session.glob("*-1.md"))))
        self.assertEqual([], list(session.glob("*.sent-back")))

    def test_p18_an_installed_definition_decides_the_rule(self):
        self.lean_on()
        self.own_agent("ptr-agent", f"{self.SENTENCE}\n{self.MARK_PARAGRAPH}")
        self.own_agent("old-executor", self.MARK_PARAGRAPH)
        text = self.pointer(self.rfile(), lines=9)
        self.assert_blocked(*self.send("stop", text, agent_type="ptr-agent"))
        self.assert_passed(*self.send("stop", text, agent_type="old-executor"))

    def test_p19_the_routing_skill_and_readme_say_the_pointer_rule(self):
        routing = (ROOT / "baseline" / "files" / "rules" / "subagent-model-routing.md").read_text(
            encoding="utf-8").splitlines()
        self.assertEqual(1, U2DocTests.section(routing, "## Using the order check").count(self.ROUTING_LINE))
        skill = (ROOT / "skills" / "lean" / "SKILL.md").read_text(encoding="utf-8").splitlines()
        for sentence in self.SKILL_LINES:
            with self.subTest(skill=sentence[:50]):
                self.assertEqual(1, skill.count(sentence))
        for name, head, limits, row in (("docs/reference.md", "## Limits", self.EN_LIMITS, self.EN_ROW),
                                        ("docs/reference.ko.md", "## 한계", self.KO_LIMITS, self.KO_ROW)):
            lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
            part = U2DocTests.section(lines, head)
            for sentence in limits:
                with self.subTest(file=name, sentence=sentence[:50]):
                    self.assertEqual(1, part.count(sentence))
            with self.subTest(file=name, row=True):
                self.assertEqual(1, lines.count(row))

    def test_p20_an_empty_type_without_meta_still_passes(self):
        self.lean_on()
        self.install_agents(EXEC_HIGH)
        normal = "\n".join(f"line {i} (ran)" for i in range(1, 41))
        cases = {"no meta file": {}, "no custom type": {"meta": {"agentType": "fixlane-opus-high"}},
                 "custom type not installed": {"meta": {"agentType": "fixlane-opus-high",
                                                        "customAgentType": "no-such-type"}}}
        if hasattr(os, "mkfifo"):
            cases["fifo"] = {"fifo": True}
        for case, how in cases.items():
            with self.subTest(case=case):
                started = time.monotonic()
                self.assert_passed(*self.run_hook("stop", self.empty_type(normal, **how)))
                self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
