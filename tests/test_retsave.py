"""Tests for order retsave (leandefault U1): the return gate saves every reply, lean mode on, off or unreadable, and
only the length check stays tied to lean mode.

- ① lean off: both points save the reply, and the return record names the saved path.
- ② unreadable lean state: both points save the reply and give the warning; since order leanon the reply is judged
  as if lean mode were on (a reply over the limits is sent back or denied).
- ③ lean off: a saved reply goes through `review_rounds.py record --from-file` and is recorded.
- ④ lean off: a reply over the limits is never sent back or denied, and no send-back record or marker is written.
- ⑤ lean on: the behavior is as before (saved, sent back once for length with the saved path named).

"Off" is this project's entry `on: false` in the lean state file, which the current reader reads as off and the
next unit keeps as off. Every run uses a temporary HOME, state folder and data folder.
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HOOK = SCRIPTS / "hook_return.py"
ROUNDS = SCRIPTS / "review_rounds.py"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
SID = "00000000-0000-4000-8000-00000000e501"
AID = "a0123456789abcdef"
TIMEOUT = 60


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_retsave", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")
lane_ledger = load("lane_ledger")


def body(lines):
    return "\n".join(f"line {i} (ran)" for i in range(1, lines + 1))


class RetsaveCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.root = self.home / ".claude" / "state"  # the hook's --root and review_rounds' --home meet here
        self.data = self.tmp / "data"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()

    # --- state ------------------------------------------------------------------------------------------------
    def lean_off(self):
        """This project's entry `on: false` in the lean state file; the reader must take it as off."""
        key = devenv_state.project_roots(str(self.proj))[0]
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "lean-mode.json").write_text(json.dumps({
            "on": False, "since": "2026-12-05T00:00:00Z", "project": key,
            "projects": {key: {"on": False, "since": "2026-12-05T00:00:00Z"}}}), encoding="utf-8")
        status = devenv_state.lean_status(str(self.proj), SID, root=self.root, strict=True)
        self.assertEqual((False, "project"), (status["on"], status["scope"]), status)

    def lean_unreadable(self):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        status = devenv_state.lean_status(str(self.proj), SID, root=self.root, strict=True)
        self.assertEqual("unknown", status["scope"], status)

    def lean_on(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        self.assertTrue(devenv_state.lean_status(str(self.proj), SID, root=self.root, strict=True)["on"])

    # --- inputs -----------------------------------------------------------------------------------------------
    def fixture(self, name, **changes):
        data = json.loads((FIXTURES / f"return_{name}.json").read_text(encoding="utf-8"))
        data.update(cwd=str(self.proj), session_id=SID, agent_id=AID)
        data.update(changes)
        return data

    def stop_input(self, text, **changes):
        return self.fixture("stop", last_assistant_message=text, **changes)

    def handback_input(self, text, **changes):
        return self.fixture("handback", tool_input={"message": text}, **changes)

    def run_hook(self, mode, payload):
        args = [sys.executable, str(HOOK), mode]
        if mode == "handback":
            args += ["--data", str(self.data)]
        args += ["--root", str(self.root)]
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run(args, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(self.tmp), timeout=TIMEOUT)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    # --- reading ----------------------------------------------------------------------------------------------
    def saved(self, n=1, agent=AID):
        return self.root / "returns" / SID / f"{agent}-{n}.md"

    def returned(self):
        ledger = lane_ledger.ledger_file(self.root, lane_ledger.project_key(str(self.proj)))
        return [ev for ev, _ in lane_ledger.read_events(ledger) if ev["op"] == "returned"]

    def assert_passed(self, proc, out):
        self.assertEqual(0, proc.returncode, proc.stderr)
        if out is not None:
            self.assertNotIn("decision", out)
            self.assertNotEqual("deny", out.get("hookSpecificOutput", {}).get("permissionDecision"))


class RetsaveTests(RetsaveCase):
    def test_1_lean_off_saves_at_both_points_and_the_record_names_the_path(self):
        self.lean_off()
        stop_text, hand_text = body(3), body(4)
        self.assert_passed(*self.run_hook("stop", self.stop_input(stop_text)))
        self.assert_passed(*self.run_hook("handback", self.handback_input(hand_text, agent_id="a1")))
        self.assertEqual(stop_text.encode("utf-8"), self.saved(1).read_bytes())
        self.assertEqual(hand_text.encode("utf-8"), self.saved(1, agent="a1").read_bytes())
        self.assertEqual([str(self.saved(1)), str(self.saved(1, agent="a1"))], [r["saved"] for r in self.returned()])

    def test_2_an_unreadable_lean_state_saves_at_both_points_and_judges_as_on_with_the_warning(self):
        # order leanon (R3): an unreadable state is judged as if lean mode were on; saving and the notice stay
        self.lean_unreadable()
        stop_text, hand_text = body(40), body(41)
        for mode, payload in (("stop", self.stop_input(stop_text)),
                              ("handback", self.handback_input(hand_text, agent_id="a2"))):
            with self.subTest(mode=mode):
                proc, out = self.run_hook(mode, payload)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertEqual("block" if mode == "stop" else "deny",
                                 out.get("decision") or out["hookSpecificOutput"]["permissionDecision"], out)
                self.assertIn("lean state unreadable", (out or {}).get("systemMessage", ""), out)
        self.assertEqual(stop_text.encode("utf-8"), self.saved(1).read_bytes())
        self.assertEqual(hand_text.encode("utf-8"), self.saved(1, agent="a2").read_bytes())
        self.assertEqual([], self.returned(), "a reply sent back or denied for length is not taken")

    def test_3_a_reply_saved_with_lean_off_is_recorded_by_from_file(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        target = repo / "work" / "plan-review-verdict.md"
        target.parent.mkdir()
        verdict = "Additional instructions received: 0\nH 1 · M 0 · L 2\n{H, a, regress: b, c} (ran)\nKey decision and why: x\n"
        self.lean_off()
        self.assert_passed(*self.run_hook("stop", self.stop_input(verdict)))
        saved = self.saved(1)
        self.assertTrue(saved.is_file(), "lean off saved nothing")
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(ROUNDS), "record", str(repo), str(target), "--from-file",
                               str(saved), "--line2", "H 1 · M 0 · L 2", "--home", str(self.home)],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=TIMEOUT)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("recorded: plan-review round 1: H 1 · M 0 · L 2", proc.stdout)
        self.assertEqual(verdict.encode("utf-8"), target.read_bytes())

    def test_4_lean_off_never_sends_back_a_reply_over_the_limits(self):
        self.lean_off()
        for mode, payload in (("stop", self.stop_input(body(40))),
                              ("stop", self.stop_input("x" * 3000, agent_id="a3")),
                              ("handback", self.handback_input(body(40), agent_id="a4")),
                              ("handback", self.handback_input("x" * 3000, agent_id="a5"))):
            with self.subTest(mode=mode, agent=payload["agent_id"]):
                self.assert_passed(*self.run_hook(mode, payload))
        self.assertFalse((self.data / "handback").exists(), "lean off wrote a handback marker")
        self.assertEqual([], sorted(p.name for p in (self.root / "returns" / SID).glob("*.sent-back")))
        self.assertEqual(4, len(self.returned()), "every reply is taken")

    def test_5_lean_on_is_unchanged(self):
        self.lean_on()
        long = body(31)
        proc, out = self.run_hook("stop", self.stop_input(long))
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("block", (out or {}).get("decision"), out)
        self.assertIn(f"The full text is saved in the file {self.saved(1)}", out["reason"])
        self.assertEqual(long.encode("utf-8"), self.saved(1).read_bytes())
        self.assertTrue((self.root / "returns" / SID / f"{AID}.sent-back").exists())
        self.assertEqual([], self.returned(), "a reply sent back is not taken")
        proc, out = self.run_hook("handback", self.handback_input(long, agent_id="a6"))
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"], out)
        self.assert_passed(*self.run_hook("handback", self.handback_input(long, agent_id="a6")))
        short = "all green (ran)"
        self.assert_passed(*self.run_hook("stop", self.stop_input(short, agent_id="a7")))
        self.assertEqual(short.encode("utf-8"), self.saved(1, agent="a7").read_bytes())
        rewrite = self.root / "returns" / SID / "a6-2-rewrite.md"  # the retry after the denial for length
        self.assertEqual([str(rewrite), str(self.saved(1, agent="a7"))],
                         [r["saved"] for r in self.returned()])


class SaveFailureTests(RetsaveCase):
    """Fix pass 1 (review L2, the other model's M1): a save that fails with lean mode off or unreadable changes
    nothing but one stderr line and a record without a path."""

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO on this platform")
    def test_c_a_returns_or_session_place_that_is_not_a_folder_keeps_the_decision_off_and_unreadable(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        for state in ("off", "unreadable"):
            (self.lean_off if state == "off" else self.lean_unreadable)()
            for level in ("returns", "session"):
                for kind in ("fifo", "link", "file"):
                    for mode in ("stop", "handback"):
                        with self.subTest(state=state, level=level, kind=kind, mode=mode):
                            shutil.rmtree(self.root / "returns", ignore_errors=True)
                            if (self.root / "returns").is_symlink() or (self.root / "returns").exists():
                                os.unlink(self.root / "returns")
                            place = self.root / "returns" if level == "returns" else self.root / "returns" / SID
                            place.parent.mkdir(parents=True, exist_ok=True)
                            if kind == "fifo":
                                os.mkfifo(place)
                            elif kind == "link":
                                place.symlink_to(outside, target_is_directory=True)
                            else:
                                place.write_text("x", encoding="utf-8")
                            payload = (self.stop_input(body(40)) if mode == "stop"
                                       else self.handback_input(body(40)))
                            shutil.rmtree(self.data / "handback", ignore_errors=True)  # one denial per run
                            before = len(self.returned())
                            proc, out = self.run_hook(mode, payload)
                            if state == "off":
                                self.assert_passed(proc, out)
                                self.assertIsNone(out)
                                self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
                                self.assertIsNone(self.returned()[-1]["saved"])
                            else:  # order leanon (R3): judged as if lean mode were on, with the notice
                                self.assertEqual(0, proc.returncode, proc.stderr)
                                self.assertEqual("block" if mode == "stop" else "deny", out.get("decision") or
                                                 out["hookSpecificOutput"]["permissionDecision"], out)
                                self.assertIn("lean state unreadable", out["systemMessage"])
                                self.assertEqual(before, len(self.returned()), "a reply sent back is not taken")
                            self.assertIn("reply not saved", proc.stderr)
                            self.assertEqual([], list(outside.rglob("*")))
                            if place.is_symlink() or place.exists():
                                os.unlink(place)

    def test_d_a_home_that_cannot_be_resolved_ends_at_the_lean_state_read_before_any_save(self):
        """Without --root the state folder is Path.home()/.claude/state. When the home cannot be resolved the hook
        ends at the lean state read (devenv_state.lean_status), as at e862966, before the lean state is known and
        before any save: the new save calls are never reached, so there is no off or unreadable decision to keep."""
        hook = load("hook_return")
        for mode, payload, argv in (("stop", self.stop_input(body(40)), ["stop"]),
                                    ("handback", self.handback_input(body(40)), ["handback", "--data", str(self.data)])):
            with self.subTest(mode=mode):
                stdin = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode("utf-8")), encoding="utf-8")
                with mock.patch.object(Path, "home", side_effect=RuntimeError("Could not determine home directory.")), \
                        mock.patch.object(sys, "stdin", stdin), mock.patch.object(hook, "save_reply") as save:
                    try:
                        hook.main(argv)
                    except RuntimeError as exc:  # assertRaises drops the traceback, so it is read here
                        frames = [f.name for f in traceback.extract_tb(exc.__traceback__)]
                    else:
                        self.fail("the hook did not end at the home lookup")
                self.assertIn("lean_status", frames)
                save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
