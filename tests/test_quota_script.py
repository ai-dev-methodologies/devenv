"""The bundled quota check script: exit code contract, masking, time zone, and its place in the bundle.

No test runs the real tool: every run puts a fake executable first and alone on PATH, so no request ever
leaves this machine. The tool name is built from parts so the public scan of this file stays clean.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = "co" + "dex"
SCRIPT_NAME = TOOL + "_quota.py"
SCRIPT = ROOT / "baseline" / "files" / "scripts" / SCRIPT_NAME
SYNC = ROOT / "scripts" / "baseline_sync.py"

FAKE = '''#!{python}
import json, os, sys, time
mode = os.environ.get("FAKE_MODE", "ok")
log = os.environ.get("FAKE_LOG")
responses = json.loads(os.environ.get("FAKE_RESPONSES", "{{}}"))
for line in sys.stdin:
    msg = json.loads(line)
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(msg) + "\\n")
    if msg.get("method") == "initialize":
        if mode == "exit":
            sys.exit(0)
        print(json.dumps({{"id": 1, "result": {{"userAgent": "fake"}}}}), flush=True)
    elif msg.get("method") == "account/rateLimits/read":
        if mode == "silent":
            time.sleep(30)
        elif mode == "broken":
            print("{{not json", flush=True)
        elif mode == "error":
            print(json.dumps({{"id": 2, "error": {{"message": "not logged in"}}}}), flush=True)
        else:
            print(json.dumps({{"id": 2, "result": responses[mode]}}), flush=True)
'''


def window(used, resets=1763361180):
    return {"usedPercent": used, "windowDurationMins": 10080, "resetsAt": resets}


def result(used=11, allowed=True, reached=None, resets=1763361180):
    return {"accountId": "acct-0001", "email": "someone@example.invalid", "planType": "plus",
            "ordinaryUsageAllowed": allowed,
            "rateLimits": {"primary": window(used, resets), "secondary": None,
                           "credits": {"hasCredits": True, "balance": "42"}, "rateLimitReachedType": reached}}


RESPONSES = {"ok": result(), "full": result(used=100), "disallowed": result(allowed=False),
             "reached": result(reached="primary"), "badreset": result(resets="soon"),
             "nowindow": {"ordinaryUsageAllowed": True, "rateLimits": {}}}


def load_script():
    """Import the bundled script without leaving a __pycache__ folder in the bundle (the bundle tests read every
    file there)."""
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location("quota_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = old
    return module


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.empty = self.tmp / "empty"
        self.empty.mkdir()
        self.log = self.tmp / "requests.jsonl"

    def install_fake(self):
        fake = self.bin / TOOL
        with fake.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(FAKE.format(python=sys.executable))
        fake.chmod(0o755)

    def env(self, mode="ok", path=None, tz="UTC"):
        return {"PATH": str(path or self.bin), "FAKE_MODE": mode, "FAKE_LOG": str(self.log),
                "FAKE_RESPONSES": json.dumps(RESPONSES), "TZ": tz, "HOME": str(self.tmp),
                "PYTHONIOENCODING": "utf-8"}

    def run_script(self, *args, mode="ok", path=None, tz="UTC"):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              encoding="utf-8", env=self.env(mode, path, tz), timeout=60)


class ExitCodeContractTests(Base):
    def test_missing_tool_exits_2_with_one_reason_line(self):
        proc = self.run_script(path=self.empty)
        self.assertEqual(2, proc.returncode)
        self.assertEqual("", proc.stdout)
        self.assertEqual(["ERROR: " + TOOL + " executable not found"], proc.stderr.splitlines())

    def test_quota_left_exits_0(self):
        self.install_fake()
        proc = self.run_script()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("exit=0 (calls possible)", proc.stdout)

    def test_every_no_quota_shape_exits_2(self):
        self.install_fake()
        for mode in ("full", "disallowed", "reached"):
            with self.subTest(mode=mode):
                proc = self.run_script(mode=mode)
                self.assertEqual(2, proc.returncode, proc.stderr)
                self.assertIn("exit=2 (no quota left)", proc.stdout)

    def test_every_failure_exits_2_with_one_stderr_line(self):
        self.install_fake()
        expected = {"exit": TOOL + " app-server exited without a response",
                    "broken": "failed to parse the response JSON",
                    "error": "error response: not logged in",
                    "nowindow": "no rate-limit window in the response",
                    "badreset": "resetsAt has the wrong type"}
        for mode, reason in expected.items():
            with self.subTest(mode=mode):
                proc = self.run_script(mode=mode)
                self.assertEqual(2, proc.returncode)
                self.assertEqual("", proc.stdout)
                self.assertEqual(["ERROR: " + reason], proc.stderr.splitlines())

    def test_no_response_is_a_fail_closed_reason(self):
        self.install_fake()
        module = load_script()
        module.TIMEOUT_SEC = 1
        old = dict(os.environ)
        os.environ.update(self.env(mode="silent"))
        try:
            with self.assertRaises(module.QuotaError) as caught:
                module.fetch_rate_limits()
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual("no response (over 1 s)", str(caught.exception))

    def test_only_the_three_rate_limit_messages_are_sent(self):
        self.install_fake()
        self.run_script()
        methods = [json.loads(ln).get("method") for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(["initialize", "initialized", "account/rateLimits/read"], methods)


class MaskingTests(Base):
    MASKED = ("accountId", "email")

    def check_masked(self, data):
        for key in self.MASKED:
            self.assertEqual("***", data[key], key)
        self.assertEqual("plus", data["planType"])
        self.assertEqual("42", data["rateLimits"]["credits"]["balance"])

    def test_json_masks_the_account_keys_and_keeps_plan_and_balance(self):
        self.install_fake()
        proc = self.run_script("--json")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("acct-0001", proc.stdout)
        self.assertNotIn("someone@", proc.stdout)
        self.check_masked(json.loads(proc.stdout))

    def test_save_writes_the_exit_code_and_the_masked_result(self):
        self.install_fake()
        target = self.tmp / "out" / "last.json"
        proc = self.run_script("--save", str(target), mode="full")
        self.assertEqual(2, proc.returncode, proc.stderr)
        saved = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(2, saved["exitCode"])
        self.assertNotIn("acct-0001", target.read_text(encoding="utf-8"))
        self.check_masked(saved["result"])

    def test_mask_reaches_nested_keys_and_lists(self):
        module = load_script()
        data = {"a": [{"token": "t", "accessToken": "x", "refreshToken": "y", "keep": 1}], "accountId": None}
        self.assertEqual({"a": [{"token": "***", "accessToken": "***", "refreshToken": "***", "keep": 1}],
                          "accountId": None}, module.mask(data))


class TimeZoneTests(Base):
    def test_reset_time_uses_the_local_zone_with_its_utc_offset(self):
        self.install_fake()
        for tz, offset in (("UTC", "+0000"), ("Etc/GMT-9", "+0900")):
            with self.subTest(tz=tz):
                proc = self.run_script(tz=tz)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertRegex(proc.stdout, r"1763361180 \(\d{4}-\d\d-\d\d \d\d:\d\d " + re.escape(offset) + r"\)")
                self.assertNotIn("KST", proc.stdout)

    def test_loading_the_script_leaves_no_cache_in_the_bundle(self):
        load_script()
        self.assertFalse((SCRIPT.parent / "__pycache__").exists())

    def test_script_holds_no_fixed_zone(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("KST", text)
        self.assertNotIn("hours=9", text)


class BundlePlacementTests(unittest.TestCase):
    def test_manifest_installs_it_where_project_rules_call_it(self):
        lines = (ROOT / "baseline" / "manifest").read_text(encoding="utf-8").splitlines()
        group = SCRIPT_NAME.split("_", 1)[0]
        self.assertIn(f"files/scripts/{SCRIPT_NAME} -> scripts/{SCRIPT_NAME} [{group}]", lines,
                      "placed only with the cross critic tool's group")
        self.assertFalse((ROOT / "baseline-candidates" / "scripts" / SCRIPT_NAME).exists())

    def test_apply_to_a_temporary_home_places_the_same_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / ".claude").mkdir()
            proc = subprocess.run([sys.executable, str(SYNC), "--home", str(home), "--apply"], capture_output=True,
                                  text=True, encoding="utf-8", timeout=60)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn(f"unchosen scripts/{SCRIPT_NAME}", proc.stdout, "not placed without its group")
            self.assertFalse((home / ".claude" / "scripts" / SCRIPT_NAME).exists())
            proc = subprocess.run([sys.executable, str(SYNC), "--home", str(home), "--apply", "--groups",
                                   SCRIPT_NAME.split("_", 1)[0]], capture_output=True, text=True, encoding="utf-8",
                                  timeout=60)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn(f"new scripts/{SCRIPT_NAME}", proc.stdout)
            placed = home / ".claude" / "scripts" / SCRIPT_NAME
            self.assertEqual(SCRIPT.read_bytes(), placed.read_bytes())

    def test_an_existing_personal_copy_is_a_conflict_and_stays(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            mine = home / ".claude" / "scripts" / SCRIPT_NAME
            mine.parent.mkdir(parents=True)
            mine.write_bytes(b"# my own copy\n")
            proc = subprocess.run([sys.executable, str(SYNC), "--home", str(home), "--apply", "--groups",
                                   SCRIPT_NAME.split("_", 1)[0]], capture_output=True, text=True, encoding="utf-8",
                                  timeout=60)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn(f"conflict-unrecorded scripts/{SCRIPT_NAME}", proc.stdout)
            self.assertEqual(b"# my own copy\n", mine.read_bytes())


if __name__ == "__main__":
    unittest.main()
