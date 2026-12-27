"""Tests for scripts/hook_tasks.py (PreToolUse gate on the length of a task subject).

The hook runs as a subprocess with HOME and USERPROFILE pointed at a temporary folder and with `--root` (lean mode
state) inside it, so the real ~/.claude is never read or written. No state file means lean mode is on (the default).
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

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
HOOK = SCRIPTS / "hook_tasks.py"
TOOLS = ("TaskCreate", "TaskUpdate")
DENIED = ("[devenv] Denied: this task subject is {n} characters (limit 80); a subject is sent to the model again with "
          "every task reminder. Nothing changed, the other fields of this call included. ")
TEXT_A = DENIED + ("Next: send this call again with two changes: a subject of at most 80 characters (leave a margin, "
                   "characters are easy to miscount), and the text you cut from the subject added at the end of "
                   "\"description\". Keep every other field as it was.")
TEXT_B = DENIED + ("Next: read this task with TaskGet, then send this call again with two changes: a subject of at "
                   "most 80 characters (leave a margin, characters are easy to miscount), and a \"description\" made "
                   "of the whole saved description followed by the text you cut from the subject (a description "
                   "replaces the saved one). Keep every other field as it was.")
HANGUL = "\uac00"  # one Korean letter: 1 code point, 3 bytes in UTF-8


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_for_tasks_test", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.root, self.proj = (self.tmp / n for n in ("home", "state", "proj"))
        for folder in (self.home, self.root, self.proj):
            folder.mkdir()

    def call(self, tool="TaskCreate", **tool_input):
        if tool == "TaskUpdate":
            tool_input.setdefault("taskId", "7")
        return {"session_id": "tasks-test", "cwd": str(self.proj), "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": tool_input}

    def run_hook(self, payload, *extra, hook=HOOK, **env):
        """(exit code, answer or None, stderr); `payload` is a dict or the raw bytes of stdin."""
        stdin = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        proc = subprocess.run([sys.executable, str(hook), "--root", str(self.root), *extra], input=stdin,
                              capture_output=True, env=env, cwd=str(self.tmp), timeout=60)
        out = proc.stdout.decode("ascii")
        return proc.returncode, (json.loads(out) if out else None), proc.stderr.decode("utf-8")

    def assertDenied(self, payload, n, **env):
        """The one answer of a refusal: exactly the event, the decision and one of the two texts (no `updatedInput`).

        Which of the two a call gets is pinned by TextTests.
        """
        code, out, err = self.run_hook(payload, **env)
        self.assertEqual((0, ""), (code, err))
        self.assertIsNotNone(out, "the call was let through")
        reason = out["hookSpecificOutput"].get("permissionDecisionReason")
        self.assertIn(reason, (TEXT_A.format(n=n), TEXT_B.format(n=n)))
        self.assertEqual({"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": reason}, out["hookSpecificOutput"])
        return out

    def assertPassed(self, payload, **env):
        self.assertEqual((0, None, ""), self.run_hook(payload, **env))

    def assertError(self, result):
        """A non-blocking error: exit 1, nothing on stdout, one `hook_tasks:` line on stderr."""
        code, out, err = result
        self.assertEqual((1, None), (code, out), err)
        self.assertEqual(1, len(err.splitlines()), err)
        self.assertTrue(err.startswith("hook_tasks: "), err)
        return err

    def break_state(self):
        (self.root / "lean-mode.json").write_text("{", encoding="utf-8")


class SubjectTests(HookCase):
    def test_a_long_subject_is_refused_without_repeating_it(self):
        for tool in TOOLS:
            for n in (81, 300):
                with self.subTest(tool=tool, n=n):
                    out = self.assertDenied(self.call(tool, subject="Q" * n), n)
                    self.assertEqual({"hookSpecificOutput"}, set(out))
                    self.assertNotIn("QQ", json.dumps(out))

    def test_80_characters_pass(self):
        for name, subject in (("ascii", "a" * 80), ("korean", HANGUL * 80), ("edges", " \n" + "a" * 76 + "\n ")):
            for tool in TOOLS:
                with self.subTest(subject=name, tool=tool):
                    self.assertPassed(self.call(tool, subject=subject))

    def test_the_subject_is_counted_as_sent(self):
        for end in ("\n", "\r\n", " ", "\t" * 300):
            for tool in TOOLS:
                with self.subTest(end=end[:2], tool=tool):
                    self.assertDenied(self.call(tool, subject="a" * 80 + end), 80 + len(end))
                    self.assertDenied(self.call(tool, subject=end + "a" * 80), 80 + len(end))
        for end in ("\n", "\r\n"):
            with self.subTest(inner=end):
                self.assertPassed(self.call(subject="a" * 40 + end + "b" * (40 - len(end))))
                self.assertDenied(self.call(subject="a" * 40 + end + "b" * (41 - len(end))), 81)

    def test_other_fields_do_not_change_the_refusal(self):
        for fields in ({"description": "more"}, {"status": "completed"}, {"metadata": {"k": "v"}},
                       {"description": "more", "status": "completed", "metadata": {"k": "v"}}):
            for tool in TOOLS:
                with self.subTest(tool=tool, fields=sorted(fields)):
                    self.assertDenied(self.call(tool, subject="a" * 81, **fields), 81)

    def test_a_call_without_a_subject_string_passes(self):
        for fields in ({"status": "completed"}, {"description": "d" * 300}, {"subject": None}, {"subject": 10 ** 90},
                       {"subject": ["a" * 81]}):
            with self.subTest(fields=sorted(fields)):
                self.assertPassed(self.call("TaskUpdate", **fields))

    def test_the_same_call_with_a_short_subject_passes(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                call = self.call(tool, subject="a" * 200, description="d" * 300, status="completed")
                self.assertDenied(call, 200)
                call["tool_input"]["subject"] = "a" * 80
                self.assertPassed(call)

    def test_a_subagent_is_judged_the_same(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertDenied(dict(self.call(tool, subject="a" * 81), agent_id="a1", agent_type="t"), 81)
                self.assertPassed(dict(self.call(tool, subject="a" * 80), agent_id="a1", agent_type="t"))


class TextTests(HookCase):
    def assertText(self, payload, text):
        out = self.assertDenied(payload, 81)
        self.assertEqual(text.format(n=81), out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_each_call_gets_the_one_text_that_fits_it(self):
        for tool, fields, text in (("TaskCreate", {"description": "d"}, TEXT_A),
                                   ("TaskCreate", {}, TEXT_A),
                                   ("TaskUpdate", {"description": "d"}, TEXT_A),
                                   ("TaskUpdate", {}, TEXT_B),
                                   ("TaskUpdate", {"description": ""}, TEXT_B),
                                   ("TaskUpdate", {"description": " \n\t "}, TEXT_B),
                                   ("TaskUpdate", {"description": None}, TEXT_B),
                                   ("TaskUpdate", {"description": 7}, TEXT_B)):
            with self.subTest(tool=tool, fields=fields):
                self.assertText(self.call(tool, subject="a" * 81, **fields), text)

    def test_an_input_without_a_tool_name_gets_the_first_text(self):
        call = self.call("TaskUpdate", subject="a" * 81)
        del call["tool_name"]
        self.assertText(call, TEXT_A)


class LeanTests(HookCase):
    def test_lean_off_passes(self):
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertPassed(self.call(tool, subject="a" * 300))

    def test_an_unreadable_state_is_judged_as_on_and_said(self):
        self.break_state()
        out = self.assertDenied(self.call(subject="a" * 81), 81)
        self.assertEqual({"hookSpecificOutput", "systemMessage"}, set(out))
        self.assertTrue(out["systemMessage"].startswith("[devenv] lean state unknown ("), out["systemMessage"])
        self.assertIn("judged as if lean mode were on", out["systemMessage"])
        self.assertEqual(1, len(out["systemMessage"].splitlines()))

    def test_a_session_on_for_a_folder_inside_does_not_turn_the_project_on(self):
        proj = self.proj.as_posix()
        state = {"on": False, "projects": {proj: {"on": False}},
                 "sessions": {"tasks-test": {"on": True, "project": proj + "/sub"}}}
        (self.root / "lean-mode.json").write_text(json.dumps(state), encoding="utf-8")
        # the two readings differ on this state: the loose one (strict=False) counts the folder inside
        self.assertIs(True, devenv_state.lean_status(proj, "tasks-test", root=self.root)["on"])
        self.assertPassed(self.call(subject="a" * 81))

    def test_a_short_subject_never_asks_for_the_lean_state(self):
        self.break_state()
        self.assertPassed(self.call(subject="a" * 80))
        alone = self.tmp / "alone" / HOOK.name  # no devenv_state.py beside it: asking for the state is an error
        alone.parent.mkdir()
        shutil.copy(HOOK, alone)
        self.assertEqual((0, None, ""), self.run_hook(self.call(subject="a" * 80), hook=alone))
        self.assertError(self.run_hook(self.call(subject="a" * 81), hook=alone))


class InputTests(HookCase):
    def test_unreadable_input_is_a_non_blocking_error(self):
        for name, stdin in (("empty", b""), ("not json", b"{QQQ"), ("not utf-8", b'{"a": "\xff"}'), ("array", b"[]"),
                            ("deep", b"[" * 200000), ("no tool_input", b"{}"),
                            ("tool_input is text", b'{"tool_input": "QQQ"}')):
            with self.subTest(stdin=name):
                self.assertNotIn("QQQ", self.assertError(self.run_hook(stdin)))

    def test_a_stdin_that_cannot_be_read_is_a_non_blocking_error(self):
        with open(self.tmp / "write-only", "wb") as stdin:  # reading it raises OSError
            proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.root)], stdin=stdin,
                                  capture_output=True, cwd=str(self.tmp), timeout=60,
                                  env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        err = self.assertError((proc.returncode, proc.stdout.decode("ascii") or None, proc.stderr.decode("utf-8")))
        self.assertIn("OSError", err)

    def test_an_internal_error_says_no_subject_and_no_exception_text(self):
        (self.root / "lean-mode.json").write_text('{"on": false, "projects": {}, "sessions": {}}', encoding="utf-8")
        call = dict(self.call(subject="Q" * 81), session_id=["QQQ"])
        self.assertNotIn("QQQ", self.assertError(self.run_hook(call)))

    def test_an_unknown_argument_is_not_exit_2(self):
        for extra in (("--nope",), ("--root",), ("a\nb",)):
            with self.subTest(extra=extra):
                self.assertError(self.run_hook(self.call(subject="a" * 81), *extra))

    def test_a_lone_surrogate_is_judged(self):
        self.assertDenied(self.call(subject="\ud800" + "a" * 80), 81)
        self.assertPassed(self.call(subject="\ud800" + "a" * 79))

    def test_raw_korean_input_under_an_ascii_locale(self):
        for n in (80, 81):
            with self.subTest(n=n):
                stdin = json.dumps(self.call(subject=HANGUL * n), ensure_ascii=False).encode("utf-8")
                self.assertIn(HANGUL.encode("utf-8"), stdin)
                if n > 80:
                    self.assertDenied(stdin, n, PYTHONIOENCODING="ascii")
                else:
                    self.assertPassed(stdin, PYTHONIOENCODING="ascii")


def rows_text(n, limit=12, finished=None):
    return (f"[devenv] Denied: the task list already holds {n} rows (limit {limit}); every row is sent to the model "
            "again with each task reminder. Nothing was created. "
            + (f"Finished rows: {finished}. " if finished else "")
            + f"Next: take at least {n - limit + 1} rows off the list, and after those calls have returned, send this "
              "call again in a new message. Delete finished rows with TaskUpdate (status \"deleted\"). Fold the rows "
              "of one piece of work into one row. Move work that only waits into the file where this project keeps its "
              "remaining work (the lane ledger does not carry over to the next session). Before you delete any row, a "
              "finished one too, read it with TaskGet and save what that file does not hold. If it cannot wait, add it "
              "to the description of a related row with TaskUpdate (read the row with TaskGet first; a description "
              "replaces the saved one); with no related row, write it into that file as work to do now.")


def rows(total, *finished):
    """{id: status} of rows 1 to `total`, the ones in `finished` completed."""
    return {str(i): "completed" if i in finished else "pending" for i in range(1, total + 1)}


class RowsCase(HookCase):
    """A made-up main transcript: `notice`, `create` and `update` add the records Claude Code writes."""
    TITLE = "ROW-TITLE-NOT-TO-REPEAT"

    def setUp(self):
        super().setUp()
        # its own repository, so the row limit of one around the temporary folder is not read
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True, capture_output=True)
        self.transcript = self.tmp / "main.jsonl"
        self.lines = []
        self.calls = 0

    def add(self, **record):
        self.lines.append(json.dumps(record, ensure_ascii=False))

    def notice(self, listed, **fields):
        """A task reminder; `listed` is {id: status}, or a number of pending rows."""
        listed = rows(listed) if isinstance(listed, int) else listed
        content = [{"id": i, "subject": f"{self.TITLE} {i}", "status": s, "blockedBy": []} for i, s in listed.items()]
        self.add(type="attachment", **fields,
                 attachment={"type": "task_reminder", "content": content, "itemCount": len(content)})

    def exchange(self, name, tool_input, result, text="ok", call_type="assistant", answer_type="user"):
        self.calls += 1
        use = f"toolu_{self.calls}"
        self.add(type=call_type, message={"role": "assistant", "content": [
            {"type": "tool_use", "id": use, "name": name, "input": tool_input}]})
        self.add(type=answer_type, toolUseResult=result, message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": use, "content": text}]})

    def create(self, row, **kinds):
        self.exchange("TaskCreate", {"subject": self.TITLE, "description": "d"},
                      {"task": {"id": str(row), "subject": self.TITLE}}, **kinds)

    def update(self, row, status, was="pending"):
        self.exchange("TaskUpdate", {"taskId": str(row), "status": status},
                      {"success": True, "taskId": str(row), "updatedFields": ["status"],
                       "statusChange": {"from": was, "to": status}})

    def new_task(self, tool="TaskCreate", **tool_input):
        """The call the hook judges, with the transcript as written so far."""
        self.transcript.write_text("".join(line + "\n" for line in self.lines), encoding="utf-8")
        tool_input = tool_input or {"subject": "a new task", "description": "d"}
        return dict(self.call(tool, **tool_input), transcript_path=str(self.transcript))

    def assertFull(self, payload, n, limit=12, finished=None, keys=("hookSpecificOutput",)):
        """The one answer of a refusal for the rows: exactly these keys and this text (no `updatedInput`)."""
        code, out, err = self.run_hook(payload)
        self.assertEqual((0, ""), (code, err))
        self.assertIsNotNone(out, "the call was let through")
        self.assertEqual(set(keys), set(out))
        self.assertEqual({"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": rows_text(n, limit, finished)},
                         out["hookSpecificOutput"])
        self.assertNotIn("NOT-TO-REPEAT", json.dumps(out))
        return out


class RowCountTests(RowsCase):
    def test_a_full_list_refuses_a_new_task(self):
        for total in (12, 36):
            with self.subTest(rows=total):
                self.lines = []
                self.notice(total)
                self.assertFull(self.new_task(), total)

    def test_eleven_rows_pass_in_silence(self):
        self.notice(rows(11, 3, 7))
        self.assertPassed(self.new_task())

    def test_the_finished_rows_are_named_by_their_state_now(self):
        self.notice(rows(12, 3, 7, 10))
        self.update(2, "completed")
        self.update(7, "in_progress", was="completed")
        self.assertFull(self.new_task(), 12, finished="#2 #3 #10")

    def test_at_most_ten_finished_rows_are_named(self):
        self.notice(rows(36, *range(20, 30)))
        self.assertFull(self.new_task(), 36, finished=" ".join(f"#{i}" for i in range(20, 30)))
        self.update(5, "completed")
        self.update(36, "completed")
        self.assertFull(self.new_task(), 36,
                        finished=" ".join(f"#{i}" for i in (5, *range(20, 29))) + " and 2 more")

    def test_only_a_number_made_of_digits_is_named(self):
        self.notice(dict(rows(11), **{"NOT-TO-REPEAT": "completed", "\u00b2": "completed"}))
        self.assertFull(self.new_task(), 13)

    def test_successful_calls_after_the_notice_count(self):
        self.notice(11)
        self.create(12)
        self.assertFull(self.new_task(), 12)
        self.update(12, "deleted")
        self.assertPassed(self.new_task())

    def test_a_row_deleted_after_the_notice_does_not_count(self):
        self.notice(rows(12, 4))
        self.update(4, "deleted", was="completed")
        self.assertPassed(self.new_task())

    def test_calls_that_changed_nothing_do_not_count(self):
        self.notice(11)
        self.exchange("TaskCreate", {"subject": "x"}, "Error: refused", "refused")
        self.assertPassed(self.new_task())
        self.create(12)
        for result in ("Error: refused by a hook",
                       {"success": False, "taskId": "4", "updatedFields": [], "error": "busy"}):
            self.exchange("TaskUpdate", {"taskId": "4", "status": "deleted"}, result, "refused")
        self.exchange("TaskUpdate", {"taskId": "4", "status": "completed"}, "Error: refused by a hook", "refused")
        self.assertFull(self.new_task(), 12)

    def test_a_deletion_without_an_answer_yet_does_not_count(self):
        self.notice(12)
        self.add(type="assistant", message={"role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_x", "name": "TaskUpdate",
             "input": {"taskId": "4", "status": "deleted"}}]})
        self.assertFull(self.new_task(), 12)

    def test_a_repeated_call_in_another_kind_of_record_does_not_count(self):
        self.notice(11)
        self.create(12, call_type="api-request-blob", answer_type="api-request-blob")
        self.create(13, call_type="api-request-blob")
        self.create(14, answer_type="api-request-blob")
        self.assertPassed(self.new_task())

    def test_an_answer_written_twice_counts_once(self):
        self.notice(10)
        self.create(12)
        answer = self.lines[-1]
        self.update(12, "deleted")
        self.lines.append(answer)
        self.create(11)
        self.assertPassed(self.new_task())
        self.notice(11)  # the answer again, now with a notice between the two
        self.lines.append(answer)
        self.assertPassed(self.new_task())
        self.create(13)
        self.assertFull(self.new_task(), 12)

    def test_the_last_notice_is_the_one_that_counts(self):
        self.notice(36)
        self.create(37)
        self.notice(5)
        self.assertPassed(self.new_task())
        self.notice(14)
        self.assertFull(self.new_task(), 14)

    def test_a_line_separator_inside_a_record_does_not_cut_it(self):
        self.notice(11)
        text = "a\u2028b\u0085c"
        self.exchange("TaskCreate", {"subject": text}, {"task": {"id": "12", "subject": text}})
        self.assertFull(self.new_task(), 12)


class WayOutTests(RowsCase):
    def test_the_same_call_passes_once_enough_rows_are_gone(self):
        for total, k in ((12, 1), (36, 25)):
            with self.subTest(rows=total):
                self.lines = []
                self.notice(total)
                for row in range(1, k):
                    self.update(row, "deleted")
                self.assertFull(self.new_task(), 12)
                self.update(k, "deleted")
                self.assertPassed(self.new_task())

    def test_an_update_is_never_refused_for_the_rows(self):
        self.notice(rows(36, 3, 7))
        self.assertFull(self.new_task(), 36, finished="#3 #7")
        for fields in ({"taskId": "3", "status": "deleted"}, {"taskId": "7", "status": "deleted"},
                       {"taskId": "9", "description": "more"}, {"taskId": "9", "subject": "short"}):
            with self.subTest(fields=fields):
                self.assertPassed(self.new_task("TaskUpdate", **fields))

    def test_a_list_that_was_all_finished_is_not_counted_until_the_next_notice(self):
        self.notice(rows(29, *range(1, 28)))
        self.assertFull(self.new_task(), 29, finished=" ".join(f"#{i}" for i in range(1, 11)) + " and 17 more")
        self.update(28, "completed")
        self.update(29, "completed")
        self.assertPassed(self.new_task())
        self.create(30)
        self.assertPassed(self.new_task())
        self.notice(rows(12, 1))
        self.assertFull(self.new_task(), 12, finished="#1")

    def test_a_notice_of_finished_rows_only_is_not_counted(self):
        self.notice(rows(12, *range(1, 13)))
        self.assertPassed(self.new_task())

    def test_an_empty_list_is_counted_from_zero(self):
        self.notice(0)
        for row in range(1, 12):
            self.create(row)
        self.assertPassed(self.new_task())
        self.create(12)
        self.assertFull(self.new_task(), 12)

    def test_a_row_that_a_deletion_did_not_find_is_not_counted(self):
        for name, result, text in (
                ("error field", {"success": False, "taskId": "4", "updatedFields": [], "error": "Task not found"}, ""),
                ("both, as a real session answers", {"success": False, "taskId": "4", "updatedFields": [],
                                                     "error": "Task not found"}, "Task not found"),
                ("answer text", {"success": False}, "Task not found"),
                ("answer blocks", {"success": False}, [{"type": "text", "text": "Task not found"}]),
                ("a string answer", "Task not found", "")):
            with self.subTest(name):
                self.lines = []
                self.notice(12)
                self.exchange("TaskUpdate", {"taskId": "4", "status": "deleted"}, result, text)
                self.assertPassed(self.new_task())
        for name, result, text in (
                ("another hook's refusal", "Error: refused", "hook not found"),
                ("another error", {"success": False, "error": "config file not found"}, ""),
                ("another case", "Error: failed", [{"type": "text", "text": "Task #4 NOT FOUND"}]),
                ("with more text", {"success": False, "error": "Task not found"}, "Task not found: refused by a hook"),
                ("no text", {"success": False}, "")):
            with self.subTest(name):
                self.lines = []
                self.notice(12)
                self.exchange("TaskUpdate", {"taskId": "4", "status": "deleted"}, result, text)
                self.assertFull(self.new_task(), 12)
        self.lines = []
        self.notice(12)
        self.exchange("TaskUpdate", {"taskId": "4", "status": "completed"}, {"success": False}, "Task not found")
        self.assertFull(self.new_task(), 12)


class NotJudgedTests(RowsCase):
    def test_a_subagent_is_not_held_to_the_rows(self):
        self.notice(36)
        self.assertPassed(dict(self.new_task(), agent_id="a1", agent_type="t"))
        self.assertDenied(dict(self.new_task(subject="a" * 81), agent_id="a1", agent_type="t"), 81)

    def test_lean_off_passes(self):
        self.notice(36)
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        self.assertPassed(self.new_task())

    def test_rows_that_cannot_be_counted_are_said_only_while_lean_is_on(self):
        missing = dict(self.new_task(), transcript_path=str(self.tmp / "main-missing.jsonl"))
        self.add(type="attachment", attachment={"type": "task_reminder", "content": None, "itemCount": 1})
        calls = (missing, self.new_task(), dict(self.new_task(), transcript_path=None))
        for payload in calls:
            self.assertNotCounted(payload)
        self.break_state()  # an unreadable state is judged as on
        self.assertNotCounted(missing)
        (self.root / "lean-mode.json").unlink()
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        for payload in calls:
            self.assertPassed(payload)

    def test_a_sidechain_record_is_not_read(self):
        self.notice(36, isSidechain=True)
        self.assertPassed(self.new_task())
        self.notice(12)
        self.notice(3, isSidechain=True)
        self.assertFull(self.new_task(), 12)

    def test_no_notice_in_reach_passes_in_silence(self):
        call = self.new_task()
        del call["transcript_path"]
        self.assertPassed(call)
        self.create(1)
        self.assertPassed(self.new_task())
        self.notice(36)
        self.add(type="user", message={"role": "user", "content": "x" * 1000000})
        self.assertFull(self.new_task(), 36)
        self.add(type="user", message={"role": "user", "content": "x" * 50000})
        self.assertPassed(self.new_task())

    def assertNotCounted(self, payload):
        err = self.assertError(self.run_hook(payload))
        self.assertRegex(err, r"\Ahook_tasks: task rows not counted \([^()]+\); call let through\r?\n\Z")
        for text in ("main", str(self.tmp), "NOT-TO-REPEAT"):
            self.assertNotIn(text, err)

    def test_a_transcript_that_cannot_be_read_is_said(self):
        call = self.new_task()
        cases = [("missing", str(self.tmp / "main-missing.jsonl")), ("folder", str(self.tmp)), ("a NUL", "main\x00"),
                 ("a number", 7), ("null", None), ("a list", ["main"])]
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.tmp / "main-fifo")
            cases.append(("fifo", str(self.tmp / "main-fifo")))
        for name, value in cases:
            with self.subTest(name):
                self.assertNotCounted(dict(call, transcript_path=value))

    def test_a_last_notice_of_another_shape_is_said(self):
        for name, content in (("no content", None), ("text", "NOT-TO-REPEAT"), ("a dict", {"NOT-TO-REPEAT": 1}),
                              ("rows of text", ["NOT-TO-REPEAT"]),
                              ("a row without an id", [{"status": "pending", "subject": "x"}]),
                              ("a row without a status", [{"id": "NOT-TO-REPEAT", "subject": "x"}]),
                              ("rows without a subject", [{"id": str(i), "status": "pending"} for i in range(1, 13)]),
                              ("a subject that is no text", [{"id": "1", "status": "pending", "subject": 7}])):
            with self.subTest(name):
                self.lines = []
                self.notice(36)
                self.add(type="attachment", attachment={"type": "task_reminder", "content": content, "itemCount": 1})
                self.assertNotCounted(self.new_task())
                self.notice(12)
                self.assertFull(self.new_task(), 12)

    def test_rows_that_cannot_be_counted_do_not_lift_the_refusal_of_a_long_subject(self):
        call = self.new_task(subject="a" * 81)
        self.assertDenied(dict(call, transcript_path=str(self.tmp / "main-missing.jsonl")), 81)


class TeammateTests(RowsCase):
    """A teammate with its own session has no `agent_id`; the records of its transcript name its team and itself."""
    MARK = {"teamName": "session-0123abcd", "agentName": "helper"}

    def test_a_teammate_is_not_held_to_the_rows(self):
        for total in (12, 36):
            with self.subTest(rows=total):
                self.lines = []
                self.notice(total, **self.MARK)
                self.assertPassed(self.new_task())
                self.create(total + 1)
                self.assertPassed(self.new_task())

    def test_the_same_list_without_both_names_is_refused(self):
        for name, fields in (("none", {}), ("team only", {"teamName": "session-0123abcd"}),
                             ("agent only", {"agentName": "helper"}),
                             ("empty", {"teamName": "", "agentName": ""})):
            with self.subTest(name):
                self.lines = []
                self.notice(12, **fields)
                self.assertFull(self.new_task(), 12)

    def test_the_last_notice_says_whose_session_it_is(self):
        self.notice(12, **self.MARK)
        self.notice(12)
        self.assertFull(self.new_task(), 12)
        self.notice(12, **self.MARK)
        self.assertPassed(self.new_task())

    def test_a_long_subject_of_a_teammate_is_refused(self):
        self.notice(12, **self.MARK)
        self.assertDenied(self.new_task(subject="a" * 81), 81)


class BothTests(RowsCase):
    def slow_hook(self, seconds):
        """A copy of the hook where opening the transcript leaves the file `opened`, takes `seconds` and fails, and
        where no thread can be started (on Windows subprocess needs them)."""
        scripts = self.tmp / "scripts"
        scripts.mkdir()
        for name in (HOOK.name, "devenv_state.py", "rules_layer.py", "lane_ledger.py"):
            shutil.copy(SCRIPTS / name, scripts)
        with open(scripts / "devenv_state.py", "a", encoding="utf-8") as fh:
            fh.write(f"""

import threading
import time

_open = regular_open


def regular_open(path):
    if not str(path).endswith("main.jsonl"):
        return _open(path)
    with open({str(self.tmp / "opened")!r}, "w"):
        time.sleep({seconds})
    raise OSError("slow")


def _no_thread(self):
    raise RuntimeError("can't start new thread")


if sys.platform != "win32":
    threading.Thread.start = _no_thread
""")
        return scripts / HOOK.name

    def test_a_long_subject_is_refused_without_opening_the_transcript(self):
        hook = self.slow_hook(12)
        self.notice(12)
        for tool, text in (("TaskCreate", TEXT_A), ("TaskUpdate", TEXT_B)):
            deny = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": text.format(n=81)}}
            call = self.new_task(tool, subject="a" * 81)
            no_path = {k: v for k, v in call.items() if k != "transcript_path"}
            for name, payload in (("slow", call), ("no path", no_path), ("null", dict(call, transcript_path=None)),
                                  ("missing", dict(call, transcript_path=str(self.tmp / "no" / "main.jsonl")))):
                with self.subTest(tool=tool, transcript=name):
                    self.assertEqual((0, deny, ""), self.run_hook(payload, hook=hook))
                    self.assertFalse((self.tmp / "opened").exists(), "the transcript was opened")
            with self.subTest(tool=tool, lean="unknown"):
                self.break_state()
                code, out, err = self.run_hook(call, hook=hook)
                self.assertRegex(out.pop("systemMessage"), r"\A\[devenv\] lean state unknown \(.+\); a task subject of "
                                                           r"81 characters judged as if lean mode were on\Z")
                self.assertEqual((0, deny, ""), (code, out, err))
            (self.root / "lean-mode.json").unlink()
            with self.subTest(tool=tool, lean="off"):
                devenv_state.lean_set(False, str(self.proj), root=self.root)
                self.assertEqual((0, None, ""), self.run_hook(call, hook=hook))
            (self.root / "lean-mode.json").unlink()
            self.assertFalse((self.tmp / "opened").exists(), "the transcript was opened")

    def test_a_slow_transcript_that_fails_is_said_for_a_short_subject(self):
        hook = self.slow_hook(1)
        self.notice(12)
        self.assertPassed(self.new_task("TaskUpdate", subject="short"), hook=hook)
        self.assertFalse((self.tmp / "opened").exists(), "an update needs no rows")
        code, out, err = self.run_hook(self.new_task(), hook=hook)
        self.assertEqual((1, None, "hook_tasks: task rows not counted (transcript not readable); call let through"),
                         (code, out, err.strip()))
        self.assertTrue((self.tmp / "opened").exists())

    def test_a_long_subject_on_a_full_list_is_refused_for_one_reason_at_a_time(self):
        self.notice(rows(12, 3))
        self.assertDenied(self.new_task(subject="a" * 81), 81)
        self.assertFull(self.new_task(subject="a" * 80), 12, finished="#3")

    def test_an_unreadable_lean_state_is_judged_as_on_and_said(self):
        self.break_state()
        self.notice(11)
        self.assertPassed(self.new_task())
        self.create(12)
        keys = ("hookSpecificOutput", "systemMessage")
        said = self.assertFull(self.new_task(), 12, keys=keys)["systemMessage"]
        self.assertRegex(said, r"\A\[devenv\] lean state unknown \(.+\); a task list of 12 rows judged as if lean mode "
                               r"were on\Z")


class RowLimitTests(RowsCase):
    def layer(self, folder, value):
        folder.mkdir(exist_ok=True)
        (folder / "devenv.local.md").write_text(f"## lean-limits\n- task_rows: {value}\n", encoding="utf-8")

    def assertLimit(self, limit):
        self.lines = []
        self.notice(limit - 1)
        self.assertPassed(self.new_task())
        self.create(limit)
        self.assertFull(self.new_task(), limit, limit)

    def test_a_layer_sets_the_limit(self):
        self.layer(self.root, 14)  # the user layer under --root
        self.assertLimit(14)
        for value, limit in ((20, 20), (5, 5), (100, 48)):
            with self.subTest(project=value):
                self.layer(self.proj / ".claude", value)
                self.assertLimit(limit)


if __name__ == "__main__":
    unittest.main()
