"""Tests for order retmask: the return gate masks provider token forms and private key parts once and writes the
masked text to the saved reply and to the head of the lane ledger's return record; the length check and the send-back
judge the text as it came; a masking that fails saves nothing and records a fixed head.

The key rule (memo v4, fix pass 1): no BEGIN and END are paired. A token is found in the text as it came and only its
value is masked; a key header line has only its marker masked; on the lines after the first BEGIN marker, a base64
part of 40 or more characters holding an upper case letter, a lower case letter and a digit is masked, and the one
base64 part of the line right after such a line too (a short last body line). Line ends and the line count stay.

- ① a token: neither the saved reply nor the head holds it, lean mode on and off, at both points.
- ② a private key block with its END line: its markers and its body lines are masked.
- ③ a BEGIN line without an END line: its marker and the body parts after it; other text stays.
- C5a-C5h (memo v4 C5): neighbouring quoted headers, a short word between, quoted and header-field keys, a block
  ending where the next begins, a token glued to an END marker, a mark after a quoted BEGIN, a reply just over the
  size limit, an invisible character inside a token.
- ④ nothing to mask: the saved reply and the head are as before, byte for byte.
- ⑤ the length check and the send-back judge the text as it came.
- ⑥ a structure verdict quoting a BEGIN line, and one quoting BEGIN and END on two finding lines with other lines
  between, are recorded by `review record --from-file` from the masked saved return.
- ⑦ a masking that raises or cannot be loaded: nothing saved, the reply passes, its text is in no file of the state
  folder (saved replies and ledger alike), the record carries save_note and a fixed head.
- ⑧ the stderr line and the record carry the count, never the value; a line holding EXAMPLE is masked and counted.
- ⑨ the stop shows the masked line and the mask-failed line under the record.
- ⑩ an old record without the two fields reads as before.
- ⑪ redact's default call gives the text it gave.
- R2: redact with narrow_keys (the saved-reply rule).
- D6 (order decision 6): masking can turn the earlier-larger check of `--from-file` into a refusal.

Tokens and key headers are assembled at run time: no file of this public repository holds one.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HOOK = SCRIPTS / "hook_return.py"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
SID = "00000000-0000-4000-8000-00000000e601"
AID = "a0123456789abcdef"
TIMEOUT = 60

TOKEN = "gh" + "p_" + "a" * 36
AWS_KEY = "AK" + "IA" + "Q" * 16
AWS_SAMPLE = "AK" + "IA" + "IOSFODNN7" + "EX" + "AMPLE"  # the documented sample form: the handoff check skips its line
KEY_BEGIN = "-----BEGIN " + "OPENSSH PRIVATE" + " KEY-----"
KEY_END = "-----END " + "OPENSSH PRIVATE" + " KEY-----"
R = "REDACTED"
FAILED_HEAD = "| (head not recorded: masking failed)"
FAILED_NOTE = "mask failed"


def key_body(lines=4, width=70):
    return [(f"Qm{i}x" + "Zk9+" * 20)[:width] for i in range(lines)]


SHORT_LAST = "Ab1z+Qm9=="  # the short last body line


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_retmask", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_test(name):
    """Another test module, for its case class and helpers only (its tests are not collected here)."""
    spec = importlib.util.spec_from_file_location(f"{name}_for_retmask", ROOT / "tests" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")
lane_ledger = load("lane_ledger")
check_handoff = load("check_handoff")
hook_return = load("hook_return")
rcgate = load_test("test_rcgate")
tll = load_test("test_lane_ledger")


def run_hook(mode, payload, *, home, root, data, cwd, hook=HOOK):
    args = [sys.executable, str(hook), mode] + (["--data", str(data)] if mode == "handback" else [])
    args += ["--root", str(root)]
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    proc = subprocess.run(args, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", env=env,
                          cwd=str(cwd), timeout=TIMEOUT)
    return proc, (json.loads(proc.stdout) if proc.stdout.strip() else None)


def fixture(name, **changes):
    data = json.loads((FIXTURES / f"return_{name}.json").read_text(encoding="utf-8"))
    data.update(changes)
    return data


class RetmaskCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.root = self.home / ".claude" / "state"
        self.data = self.tmp / "data"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()

    def lean_off(self):
        key = devenv_state.project_roots(str(self.proj))[0]
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "lean-mode.json").write_text(json.dumps({
            "on": False, "since": "2026-12-05T00:00:00Z", "project": key,
            "projects": {key: {"on": False, "since": "2026-12-05T00:00:00Z"}}}), encoding="utf-8")
        self.assertFalse(devenv_state.lean_status(str(self.proj), SID, root=self.root, strict=True)["on"])

    def lean_on(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        self.assertTrue(devenv_state.lean_status(str(self.proj), SID, root=self.root, strict=True)["on"])

    def payload(self, mode, text, **changes):
        base = dict(cwd=str(self.proj), session_id=SID, agent_id=AID)
        base.update(changes)
        if mode == "stop":
            return fixture("stop", last_assistant_message=text, **base)
        return fixture("handback", tool_input={"message": text}, **base)

    def hook(self, mode, text, hook=HOOK, **changes):
        return run_hook(mode, self.payload(mode, text, **changes), home=self.home, root=self.root, data=self.data,
                        cwd=self.tmp, hook=hook)

    def saved(self, n=1, agent=AID):
        return self.root / "returns" / SID / f"{agent}-{n}.md"

    def returned(self, agent=None):
        ledger = lane_ledger.ledger_file(self.root, lane_ledger.project_key(str(self.proj)))
        return [ev for ev, _ in lane_ledger.read_events(ledger)
                if ev["op"] == "returned" and (agent is None or ev["agent_id"] == agent)]

    def assert_passed(self, proc, out):
        self.assertEqual(0, proc.returncode, proc.stderr)
        if out is not None:
            self.assertNotIn("decision", out)
            self.assertNotEqual("deny", out.get("hookSpecificOutput", {}).get("permissionDecision"))


class MaskedSaveTests(RetmaskCase):
    def test_1_a_token_is_on_neither_the_saved_reply_nor_the_head_lean_on_and_off(self):
        n = 0
        for state in ("off", "on"):
            (self.lean_off if state == "off" else self.lean_on)()
            for mode in ("stop", "handback"):
                for token in (TOKEN, AWS_KEY):
                    n += 1
                    agent = f"a{n}"
                    with self.subTest(state=state, mode=mode, token=token[:4]):
                        text = f"all green (ran)\nset the variable to {token} before the run (ran)\nnext: merge"
                        masked = text.replace(token, R)
                        proc, out = self.hook(mode, text, agent_id=agent)
                        self.assert_passed(proc, out)
                        self.assertEqual(masked.encode("utf-8"), self.saved(1, agent).read_bytes())
                        (rec,) = self.returned(agent)
                        self.assertNotIn(token, rec["head"])
                        self.assertEqual(lane_ledger.return_head(masked), rec["head"])
                        self.assertEqual(str(self.saved(1, agent)), rec["saved"])
                        self.assertNotIn(token, proc.stdout + proc.stderr)

    def test_2_a_private_key_block_has_its_markers_and_body_masked(self):
        self.lean_off()
        lines = ["Deploy key:", KEY_BEGIN, *key_body(), SHORT_LAST, KEY_END, "Rotate it after the run (ran)"]
        masked = "\n".join(["Deploy key:"] + [R] * (len(key_body()) + 3) + ["Rotate it after the run (ran)"])
        self.assert_passed(*self.hook("stop", "\n".join(lines)))
        self.assertEqual(masked.encode("utf-8"), self.saved().read_bytes())
        (rec,) = self.returned()
        self.assertEqual(lane_ledger.return_head(masked), rec["head"])
        self.assertEqual(len(key_body()) + 3, rec["masked"])
        for line in key_body():
            self.assertNotIn(line, self.saved().read_text(encoding="utf-8") + rec["head"])

    def test_3_a_begin_line_without_an_end_line_masks_its_marker_and_the_body_parts_after_it(self):
        self.lean_off()
        lines = ["The header line looks like this:", "  " + KEY_BEGIN, "and the text after it stays (ran)",
                 key_body()[0], "last line"]
        masked = "\n".join([lines[0], "  " + R, lines[2], R, lines[4]])
        self.assert_passed(*self.hook("stop", "\n".join(lines)))
        self.assertEqual(masked.encode("utf-8"), self.saved().read_bytes())
        (rec,) = self.returned()
        self.assertEqual(lane_ledger.return_head(masked), rec["head"])
        self.assertEqual(2, rec["masked"])

    def saved_for(self, agent, lines):
        """Runs the stop point with `lines` (lean off) and returns the saved text and the return record."""
        proc, out = self.hook("stop", "\n".join(lines), agent_id=agent)
        self.assert_passed(proc, out)
        (rec,) = self.returned(agent)
        return self.saved(1, agent).read_text(encoding="utf-8"), rec

    def test_c5b_a_quote_with_a_short_word_between_stays(self):
        self.lean_off()
        text, _ = self.saved_for("e1", ["quoted: " + KEY_BEGIN, "and", "then: " + KEY_END + " (ran)"])
        self.assertEqual("\n".join(["quoted: " + R, "and", "then: " + R + " (ran)"]), text)

    def test_c5c_a_real_key_with_quote_marks_or_header_fields_has_its_body_masked(self):
        self.lean_off()
        b = key_body()
        cases = {
            "quote marks": (["> " + KEY_BEGIN] + [f"> {ln}" for ln in b] + ["> " + SHORT_LAST, "> " + KEY_END],
                            ["> " + R] + ["> " + R] * len(b) + ["> " + R, "> " + R]),
            "quotes": (['"' + KEY_BEGIN + '",'] + [f'"{ln}",' for ln in b] + [f'"{SHORT_LAST}",', f'"{KEY_END}"'],
                       [f'"{R}",'] * (len(b) + 2) + [f'"{R}"']),
            "header fields": ([KEY_BEGIN, "Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,0123456789ABCDEF", ""]
                              + b + [SHORT_LAST, KEY_END],
                              [R, "Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,0123456789ABCDEF", ""]
                              + [R] * len(b) + [R, R]),
        }
        for n, (case, (lines, expected)) in enumerate(cases.items(), 1):
            with self.subTest(case=case):
                text, rec = self.saved_for(f"f{n}", lines)
                self.assertEqual("\n".join(expected), text)
                for line in b + [SHORT_LAST]:
                    self.assertNotIn(line, text + rec["head"])

    def test_c5d_a_block_that_ends_where_the_next_begins_has_the_second_body_masked(self):
        self.lean_off()
        b = key_body(4)
        lines = [KEY_BEGIN, b[0], b[1], KEY_END + " " + KEY_BEGIN, b[2], b[3], KEY_END, "done (ran)"]
        text, _ = self.saved_for("g1", lines)
        self.assertEqual("\n".join([R, R, R, R + " " + R, R, R, R, "done (ran)"]), text)

    def test_c5e_a_token_glued_to_an_end_marker_is_masked(self):
        self.lean_off()
        text, rec = self.saved_for("h1", [KEY_BEGIN, key_body()[0], KEY_END + TOKEN, "done (ran)"])
        self.assertEqual("\n".join([R, R, R + R, "done (ran)"]), text)
        self.assertNotIn(TOKEN, text + rec["head"])

    def test_c5f_the_mark_after_a_quoted_begin_header_stays(self):
        self.lean_off()
        text, _ = self.saved_for("i1", ["The reply quoted " + KEY_BEGIN + " (read)", "and nothing else (ran)"])
        self.assertEqual("\n".join(["The reply quoted " + R + " (read)", "and nothing else (ran)"]), text)

    def test_c5g_a_reply_just_over_the_size_limit_is_not_saved_even_when_masking_shrinks_it(self):
        self.lean_off()
        tokens = (TOKEN + "\n") * 1000
        text = tokens + "y" * (hook_return.SAVE_MAX + 10 - len(tokens))
        self.assertEqual(hook_return.SAVE_MAX + 10, len(text.encode("utf-8")))
        self.assertLessEqual(len(text.replace(TOKEN, R).encode("utf-8")), hook_return.SAVE_MAX)
        proc, out = self.hook("stop", text)
        self.assert_passed(proc, out)
        self.assertIn(f"reply not saved ({hook_return.SAVE_MAX + 10} bytes, over {hook_return.SAVE_MAX})", proc.stderr)
        self.assertEqual([], sorted((self.root / "returns" / SID).glob(f"{AID}-*")))
        (rec,) = self.returned()
        self.assertIsNone(rec["saved"])
        self.assertNotIn(TOKEN, rec["head"])

    def test_c5h_an_invisible_character_inside_a_token_leaves_no_token_form_in_the_head(self):
        self.lean_off()
        for n, mark in enumerate(("​", "­", "\x07"), 1):  # zero width space, soft hyphen, a control
            with self.subTest(mark=repr(mark)):
                split = TOKEN[:10] + mark + TOKEN[10:]
                proc, out = self.hook("stop", f"set {split} before the run (ran)", agent_id=f"j{n}")
                self.assert_passed(proc, out)
                (rec,) = self.returned(f"j{n}")
                self.assertNotIn(TOKEN, rec["head"])
                self.assertFalse([kind for kind, pattern in check_handoff.SECRET_PATTERNS
                                  if pattern.search(rec["head"])], rec["head"].encode("unicode_escape"))
                self.assertEqual(lane_ledger.return_head(f"set {R} before the run (ran)"), rec["head"])

    def test_4_nothing_to_mask_saves_and_records_the_text_as_before(self):
        self.lean_off()
        texts = {
            "plain": "all green (ran)\r\nnext: merge\n",
            "prose": "Send the bearer token in the header; sk-short; ghp_ is a prefix (ran)",
            "base64 run": "\n".join(["three long lines, no BEGIN line:"] + key_body(3)),
        }
        for n, (case, text) in enumerate(texts.items(), 1):
            agent = f"b{n}"
            with self.subTest(case=case):
                proc, out = self.hook("stop", text, agent_id=agent)
                self.assert_passed(proc, out)
                self.assertEqual("", proc.stderr)
                self.assertEqual(text.encode("utf-8"), self.saved(1, agent).read_bytes())
                (rec,) = self.returned(agent)
                self.assertEqual(lane_ledger.return_head(text), rec["head"])
                self.assertEqual(0, rec.get("masked", 0))
                self.assertIsNone(rec.get("save_note"))

    def test_5_the_length_check_and_the_send_back_judge_the_text_as_it_came(self):
        self.lean_on()
        text = "\n".join(f"{i:02d} {TOKEN} {TOKEN} (ran)" for i in range(28))
        masked = text.replace(TOKEN, R)
        chars, lines = hook_return.count_chars(text), hook_return.count_lines(text)
        self.assertGreater(chars, 2500)
        self.assertLessEqual(hook_return.count_chars(masked), 2500, "masked, it would be within the limit")
        self.assertLessEqual(lines, 30)
        proc, out = self.hook("stop", text)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("block", (out or {}).get("decision"), out)
        self.assertIn(f"{chars}-character return", out["reason"])
        self.assertIn(str(self.saved()), out["reason"])
        self.assertEqual(masked.encode("utf-8"), self.saved().read_bytes())
        self.assertTrue((self.root / "returns" / SID / f"{AID}.sent-back").exists())
        self.assertEqual([], self.returned(), "a reply sent back is not taken")
        proc, out = self.hook("handback", text, agent_id="a9")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"], out)
        self.assertIn(f"{chars}-character return", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertNotIn(TOKEN, proc.stdout + proc.stderr)

    def test_8_the_stderr_line_and_the_record_carry_the_count_and_an_example_line_counts(self):
        self.lean_off()
        lines = [f"first {TOKEN} (ran)", f"second {TOKEN}", f"the docs sample {AWS_SAMPLE}", "plain line"]
        proc, out = self.hook("stop", "\n".join(lines))
        self.assert_passed(proc, out)
        self.assertEqual(["hook_return: 3 line(s) of the reply masked as secret-like before it is saved and recorded"],
                         proc.stderr.strip().splitlines())
        (rec,) = self.returned()
        self.assertEqual(3, rec["masked"])
        self.assertIsNone(rec.get("save_note"))
        ledger = lane_ledger.ledger_file(self.root, lane_ledger.project_key(str(self.proj))).read_text(encoding="utf-8")
        for value in (TOKEN, AWS_SAMPLE):
            self.assertNotIn(value, proc.stderr + ledger + self.saved().read_text(encoding="utf-8"))


class MaskFailureTests(RetmaskCase):
    """⑦: a broken masking module (cannot be loaded, raises, or is missing) in a copy of the scripts folder."""

    BROKEN = {
        "unloadable": "raise ImportError('masking module broken')\n",
        "raises": "def redact(text, **kw):\n    raise RuntimeError('masking broke')\n",
        "missing": None,
    }

    def copied_hook(self, body):
        scripts = self.tmp / f"scripts-{len(list(self.tmp.glob('scripts-*')))}"
        shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        if body is None:
            (scripts / "check_handoff.py").unlink()
        else:
            (scripts / "check_handoff.py").write_text(body, encoding="utf-8")
        return scripts / "hook_return.py"

    def state_files(self):
        return [p for p in self.root.rglob("*") if p.is_file()] + [p for p in self.data.rglob("*") if p.is_file()]

    def test_7_a_masking_that_fails_saves_nothing_records_a_fixed_head_and_passes(self):
        n = 0
        for case, body in self.BROKEN.items():
            hook = self.copied_hook(body)
            for state, mode in (("off", "stop"), ("off", "handback"), ("on", "stop"), ("on", "handback")):
                (self.lean_off if state == "off" else self.lean_on)()
                n += 1
                agent = f"c{n}"
                with self.subTest(case=case, state=state, mode=mode):
                    words = f"only this reply holds these words {case} {n} (ran)"
                    proc, out = self.hook(mode, f"{words}\nset {TOKEN} (ran)", hook=hook, agent_id=agent)
                    self.assert_passed(proc, out)
                    if state == "off":
                        self.assertIsNone(out)
                    self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
                    self.assertIn("masking failed", proc.stderr)
                    self.assertEqual([], sorted((self.root / "returns" / SID).glob(f"{agent}-*")))
                    (rec,) = self.returned(agent)
                    self.assertIsNone(rec["saved"])
                    self.assertEqual(FAILED_HEAD, rec["head"])
                    self.assertEqual(FAILED_NOTE, rec["save_note"])
                    for path in self.state_files():
                        held = path.read_bytes()
                        self.assertNotIn(words.encode("utf-8"), held, path)
                        self.assertNotIn(TOKEN.encode("utf-8"), held, path)
                    self.assertNotIn(TOKEN, proc.stdout + proc.stderr)


class StructureFromFileTests(rcgate.GateCase):
    """⑥ and D6: saved returns written by the hook, recorded by `review record --from-file` (test_rcgate's case)."""

    def hook_save(self, name, text):
        root = self.home / ".claude" / "state"
        payload = fixture("stop", last_assistant_message=text, cwd=str(self.repo), session_id=rcgate.SESSION,
                          agent_id=rcgate.agent_id(name))
        proc, out = run_hook("stop", payload, home=self.home, root=root, data=self.tmp / "data", cwd=self.tmp)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIsNone(out)
        found = sorted((root / "returns" / rcgate.SESSION).glob(f"{rcgate.agent_id(name)}-*.md"))
        return found[-1], proc

    def test_6_structure_verdicts_quoting_key_lines_are_recorded_from_the_masked_saved_return(self):
        # (a) one finding line quotes a BEGIN line: that line alone is masked
        full = rcgate.structure_lines(self.stand("x"))
        quoted = [ln + " · quoted: " + KEY_BEGIN if ln.startswith("지적: x-goal r1 · finding 1 ") else ln for ln in full]
        self.assertNotEqual(full, quoted)
        saved, proc = self.hook_save("quote", rcgate.text_of(quoted))
        masked = [ln.replace(KEY_BEGIN, R) for ln in quoted]
        self.assertEqual(rcgate.text_of(masked).encode("utf-8"), saved.read_bytes())
        self.assertIn("1 line(s) of the reply masked", proc.stderr)
        rec = self.record_structure(saved)
        self.assertEqual(rcgate.OK, rec.returncode, rec.stdout + rec.stderr)
        self.assertEqual([("x-structure", "1")], [(r[0], r[1]) for r in self.rows_of("x-structure")])
        target = self.work / "x-structure-verdict.md"
        self.assertEqual(saved.read_bytes(), target.read_bytes())
        # (b) BEGIN and END on two finding lines with two other finding lines between: those two lines alone
        full = rcgate.structure_lines(self.stand("w"))
        begin_at = full.index(next(ln for ln in full if ln.startswith("지적: w-goal r1 · finding 1 ")))
        end_at = full.index(next(ln for ln in full if ln.startswith("지적: w-judge r1 · finding 1 ")))
        self.assertEqual(3, end_at - begin_at, "two finding lines stand between")
        quoted = list(full)
        quoted[begin_at] += " · quoted: " + KEY_BEGIN
        quoted[end_at] += " · quoted: " + KEY_END
        saved, proc = self.hook_save("pair", rcgate.text_of(quoted))
        masked = [ln.replace(KEY_BEGIN, R).replace(KEY_END, R) for ln in quoted]
        self.assertEqual(rcgate.text_of(masked).encode("utf-8"), saved.read_bytes())
        self.assertIn("2 line(s) of the reply masked", proc.stderr)
        rec = self.record_structure(saved, unit="w")
        self.assertEqual(rcgate.OK, rec.returncode, rec.stdout + rec.stderr)
        self.assertEqual(1, len(self.rows_of("w-structure")))

    def test_c5a_both_headers_quoted_on_two_neighbouring_finding_lines_are_recorded(self):
        full = rcgate.structure_lines(self.stand("v"))
        first = full.index(next(ln for ln in full if ln.startswith("지적: v-goal r1 · finding 1 ")))
        self.assertTrue(full[first + 1].startswith("지적: v-goal r1 · finding 2 "), full)
        quoted = list(full)
        quoted[first] += " · quoted: " + KEY_BEGIN
        quoted[first + 1] += " · quoted: " + KEY_END
        saved, _ = self.hook_save("neighbours", rcgate.text_of(quoted))
        masked = [ln.replace(KEY_BEGIN, R).replace(KEY_END, R) for ln in quoted]
        self.assertEqual(rcgate.text_of(masked).encode("utf-8"), saved.read_bytes())
        rec = self.record_structure(saved, unit="v")
        self.assertEqual(rcgate.OK, rec.returncode, rec.stdout + rec.stderr)
        self.assertEqual(1, len(self.rows_of("v-structure")))

    def test_g1_numbers_on_option_and_pick_lines_after_an_identifier_line_stay_and_the_verdict_is_recorded(self):
        """Fix pass 2: a long CamelCase name with a digit is masked as a body part (a known limit), and the option or
        pick line right after it keeps its number: its other text holds letters, so it is no short last body line."""
        full = rcgate.structure_lines(self.stand("u"))
        lines = []
        for ln in full:
            if ln.startswith("지적: u-goal r1 · finding 1 "):
                ln += " · quoted: " + KEY_BEGIN
            elif ln.startswith("공통 원인:"):
                ln = "공통 원인: ReturnGateMaskingNarrowRuleForSavedReplies2Check 한 곳에 몰려 있다"
            elif ln.startswith("구조 안 1:"):
                ln = "구조 안 1: 모든 자리가 부르는 검사 하나 · 대가: 함수 하나 더"
            elif ln.startswith("구조 안 2:"):
                ln = "구조 안 2: TableOfPlacesReadByOneLoopForReturnMasking2 표 · 대가: 표를 지켜야 한다"
            elif ln.startswith("권하는 안:"):
                ln = "권하는 안: 구조 안 1. 원인을 없앤다"
            lines.append(ln)
        saved, _ = self.hook_save("numbers", rcgate.text_of(lines))
        masked = [ln.replace(KEY_BEGIN, R).replace("ReturnGateMaskingNarrowRuleForSavedReplies2Check", R)
                  .replace("TableOfPlacesReadByOneLoopForReturnMasking2", R) for ln in lines]
        self.assertEqual(rcgate.text_of(masked).encode("utf-8"), saved.read_bytes())
        self.assertIn("구조 안 1: 모든 자리가", saved.read_text(encoding="utf-8"))
        self.assertIn("권하는 안: 구조 안 1. ", saved.read_text(encoding="utf-8"))
        rec = self.record_structure(saved, unit="u")
        self.assertEqual(rcgate.OK, rec.returncode, rec.stdout + rec.stderr)
        self.assertEqual(1, len(self.rows_of("u-structure")))

    def test_d6_masking_can_turn_the_earlier_larger_check_into_a_refusal(self):
        """Order decision 6: the check is kept as it is; this pins that the refusal can happen."""
        line2 = "H 1 · M 0 · L 2"
        base = f"Additional instructions received: 0\n{line2}\n{{H, a, b, c}} (ran)\nKey decision and why: x\n"
        first, second = base + "n" * 30 + "\n", base + f"{TOKEN} {TOKEN}\n"
        size = len(first.encode("utf-8"))
        self.assertGreater(len(second.encode("utf-8")), size, "as it came, the second reply is the larger")
        self.assertLess(len(second.replace(TOKEN, R).encode("utf-8")), size, "masked, it is the smaller")
        self.hook_save("rounds", first)
        saved, _ = self.hook_save("rounds", second)
        self.assertTrue(saved.name.endswith("-2.md"), saved.name)
        proc = self.run_tool(self.work / "plan-review-verdict.md", "--from-file", saved, "--line2", line2)
        self.assertEqual(rcgate.USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("smaller than the earlier saved return", proc.stderr)


class ShownLinesTests(tll.Case):
    """⑨ and ⑩: what the main session's stop shows for a return record."""

    A, B = "a1111111111111111", "a2222222222222222"

    def stop(self):
        payload = {"session_id": tll.SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": "", "background_tasks": []}
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now)

    def ret(self, aid, head, saved, **fields):
        rid = f"{aid}-5-r"
        self.event("returned", ago=5, id=rid, agent_id=aid, head=head, saved=saved, **fields)
        return rid

    def item(self, out, aid):
        (found,) = [b for b in out["block"] if f"({aid})" in b.split("\n")[0]]
        return found

    def test_9_the_stop_shows_the_masked_line_and_the_mask_failed_line(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        self.lane(self.B, name="bf", finished=True, age=30)
        first = self.ret(self.A, "| all green\n| set REDACTED", "/state/returns/s/x-1.md", masked=2, save_note=None)
        second = self.ret(self.B, FAILED_HEAD, None, masked=0, save_note=FAILED_NOTE)
        out = self.stop()
        self.assertIn(f"\n  return {first} · full text: /state/returns/s/x-1.md\n  | all green\n  | set REDACTED\n"
                      "  2 line(s) of the whole return masked as secret-like (this head and the full text, when one was saved, hold them masked)", self.item(out, self.A))
        self.assertIn(f"\n  return {second}\n  {FAILED_HEAD}\n"
                      "  not saved: masking failed (so `--from-file` cannot use this return)", self.item(out, self.B))
        self.assertEqual(sorted([first, second]), sorted(out["shown"]))

    def test_10_an_old_record_without_the_two_fields_reads_as_before(self):
        for case, fields in (("old", {}), ("zero", {"masked": 0, "save_note": None})):
            with self.subTest(case=case):
                self.ledger().unlink(missing_ok=True)
                self.lane(self.A, name="bg", finished=True, age=30)
                rid = self.ret(self.A, "| all green", "/x/a-1.md", **fields)
                out = self.stop()
                self.assertEqual([f"returned lane bg ({self.A}): 1 return(s) not shown yet; "
                                  f"{self.ll.SHOWN_SENTENCE}\n  return {rid} · full text: /x/a-1.md\n  | all green"],
                                 out["block"])
                self.assertEqual([rid], out["shown"])


class RedactTests(unittest.TestCase):
    BODY = key_body()

    def cases(self):
        """(name, text, the default answer or None when ⑪ does not pin it, the narrow_keys answer)."""
        b = self.BODY
        google = "AI" + "za" + "e" * 35
        path_part = "/opt/Tools2/Build/Release3/LibCore/Module9"
        joined = (
            ("block with END", ["Deploy key:", KEY_BEGIN, b[0], b[1], KEY_END, "after"],
             ["Deploy key:", R, R, R, R, "after"], ["Deploy key:", R, R, R, R, "after"]),
            ("BEGIN without END", ["x", "  " + KEY_BEGIN, "text", b[0], ""],
             ["x", "  " + R, R, R, ""], ["x", "  " + R, "text", R, ""]),
            ("base64 run without BEGIN", [b[0], b[1], b[2]], [R, R, R], [b[0], b[1], b[2]]),
            ("END without BEGIN", [b[0], KEY_END, "z"], [R, R, "z"], [b[0], R, "z"]),
            ("tokens", [f"use {TOKEN} and {AWS_SAMPLE}"], [f"use {R} and {R}"], [f"use {R} and {R}"]),
            ("other text between", [KEY_BEGIN, "quoted text", KEY_END], [R, R, R], [R, "quoted text", R]),
            ("quoted lines keep their other text", ["a: " + KEY_BEGIN, "two words", "b: " + KEY_END + " tail"],
             ["a: " + R, R, R + " tail"], ["a: " + R, "two words", "b: " + R + " tail"]),
            ("a block after a quoted header", [KEY_BEGIN, "quoted text", KEY_BEGIN, b[0], KEY_END],
             [R, R, R, R, R], [R, "quoted text", R, R, R]),
            ("blank lines in the body", [KEY_BEGIN, b[0], "", b[1], KEY_END], [R] * 5, [R, R, "", R, R]),
            ("a short last body line", [KEY_BEGIN, b[0], SHORT_LAST, KEY_END], None, [R, R, R, R]),
            ("a prose line after the body stays", [KEY_BEGIN, b[0], "Rotate it", "done"], None,
             [R, R, "Rotate it", "done"]),
            ("a lower case hash after BEGIN stays", [KEY_BEGIN, "sha " + "0123456789abcdef" * 4], None,
             [R, "sha " + "0123456789abcdef" * 4]),
            ("a long mixed path part after BEGIN is masked (a known limit)", [KEY_BEGIN, "see " + path_part + " (ran)"],
             None, [R, f"see {R} (ran)"]),
            ("a one-line key", ["x " + KEY_BEGIN + b[0] + KEY_END + " y"], None, [f"x {R}{R}{R} y"]),
            ("a token inside a body part is masked once", [KEY_BEGIN, google + "Q1xZ"], None, [R, R]),
        )
        crlf = "x\r\n" + "\r\n".join([KEY_BEGIN, b[0], SHORT_LAST, KEY_END]) + "\r\n"
        return tuple((n, "\n".join(t), None if d is None else "\n".join(d), "\n".join(w)) for n, t, d, w in joined) + (
            ("CRLF line ends stay", crlf, None, "x\r\n" + "\r\n".join([R] * 4) + "\r\n"),)

    def test_11_the_default_call_gives_the_text_it_gave(self):
        for name, text, default, _ in self.cases():
            if default is not None:
                with self.subTest(case=name):
                    self.assertEqual(default, check_handoff.redact(text))

    def narrow(self, lines):
        return check_handoff.redact("\n".join(lines), narrow_keys=True).split("\n")

    def test_g2_an_english_one_word_heading_after_a_body_line_stays(self):
        for heading in ("## Summary", "# Notes2", "### Next"):  # a bare word alone reads as a short last line
            with self.subTest(heading=heading):
                self.assertEqual([R, R, heading, "done"], self.narrow([KEY_BEGIN, self.BODY[0], heading, "done"]))

    def test_g3_a_short_last_line_with_quote_marks_or_indentation_only_is_still_masked(self):
        for line, masked in (("> " + SHORT_LAST, "> " + R), ("    " + SHORT_LAST, "    " + R),
                             ('"' + SHORT_LAST + '",', '"' + R + '",'), ("'" + SHORT_LAST + "'", "'" + R + "'"),
                             ("`" + SHORT_LAST + "`", "`" + R + "`"), (SHORT_LAST + "\r", R + "\r")):
            with self.subTest(line=line[:3]):
                self.assertEqual([R, R, masked, R], self.narrow([KEY_BEGIN, self.BODY[0], line, KEY_END]))

    def test_g4_a_short_last_line_with_a_line_number_stays_a_known_limit(self):
        for line in ("12: " + SHORT_LAST, "12 | " + SHORT_LAST, "L12 " + SHORT_LAST):
            with self.subTest(line=line[:4]):
                self.assertEqual([R, R, line, R], self.narrow([KEY_BEGIN, self.BODY[0], line, KEY_END]))

    def test_r2_the_narrow_rule_of_the_saved_reply(self):
        for name, text, _, narrow in self.cases():
            with self.subTest(case=name):
                got = check_handoff.redact(text, narrow_keys=True)
                self.assertEqual(narrow, got)
                self.assertEqual(text.count("\n"), got.count("\n"), "masking keeps the line count")
                self.assertEqual(text.count("\r"), got.count("\r"), "and the line ends")


if __name__ == "__main__":
    unittest.main()
