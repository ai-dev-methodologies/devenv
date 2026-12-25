#!/usr/bin/env python3
"""PreToolUse hook for TaskCreate and TaskUpdate: while lean mode is on, refuse a task subject over 80 characters, and a
new task of the main thread while the task list holds 12 rows.

  hook_tasks.py [--root DIR]

Claude Code sends every task's subject to the model again with each task reminder, so a long one, and a long list, is
paid for many times. The hook reads one PreToolUse input (JSON object, UTF-8) on stdin and judges the subject in the
calls of the main thread and of subagents alike (they share the list), the rows in the main thread's only.
- `tool_input.subject` is a string of more than SUBJECT_LIMIT characters (code points, counted as sent) while lean
  mode is on (devenv_state.lean_status, strict, for the input's `cwd` and `session_id`): `permissionDecision: deny`,
  whatever other fields the call has. The refused call changes nothing; the same call with a shorter subject passes.
  The input is never rewritten. The reason is DENIED and one way to send the call again: READ_FIRST for a call other
  than TaskCreate whose `description` is not a string with more than blanks (a description replaces the saved one),
  ADD_CUT_TEXT for every other call, one without a `tool_name` included.
- A TaskCreate without `agent_id` while the list holds `task_rows` rows or more (rules_layer.task_limits: 12, set in
  `## lean-limits` of the user layer or the project layer of `cwd`, 48 at most) and lean mode is on: denied too. The
  reason is ROWS_DENIED, the numbers of the finished rows (FINISHED_SHOWN at most) and MAKE_ROOM; no subject is in
  it. With a long subject as well, one refusal holds both reasons. A TaskUpdate is never refused for the rows: it is
  the way to make room. The hook changes and deletes no task.
- Any other call (no subject, a shorter one, one that is not a string, a shorter list, lean mode off): no output.
Lean mode is asked for only when a limit is reached or the rows cannot be counted. An unreadable lean state is judged
as on, and the refusal then carries a `systemMessage` that says so. A long subject is judged before the transcript is
read, and the rows then get ROWS_SECONDS: past them the refusal names the subject alone.

The rows (task_rows) are counted in the last WINDOW bytes of the main transcript (`transcript_path`): the ids of the
last `task_reminder`, with the tasks created after it and without the ones deleted after it, or that a deletion did
not find (NO_SUCH_ROW). A finished row counts: it is sent again like any other. The answer to one call counts once,
and sidechain records are left out. The number is not known, and the call passes without a word, when the input has no
`transcript_path`, when no reminder is in the window, and from the moment every row counted is completed until the
next reminder (Claude Code clears a finished list and leaves no record of it).

`--root DIR` (tests and replay only) replaces the lean mode state folder and the user layer's. No environment
variable changes it.
Exit: 0 decided (refused or not). 1 for input that is not a JSON object with a `tool_input` object, a bad argument, a
transcript that cannot be read, a last reminder of another shape or an internal error, with one `hook_tasks: ...` line
on stderr that holds neither a subject, a path nor the exception's text: a non-blocking error, so the call goes ahead
(a long subject is refused all the same when only the rows cannot be counted, and with lean mode off rows that cannot
be counted are not said: exit 0, no output). Exit 2 is never used (it would block the call).

Limits: a long subject already saved stays as it is, a list already long stays so until the next TaskCreate, and a
hook that outruns its registered `timeout` (10 seconds) lets the call through. TaskCreate calls of one message do not
count each other, and a TaskCreate in one message with the deletions that make room is refused again. A row a subagent
added or deleted counts from the next reminder.
"""
import argparse
import importlib.util
import json
import sys
import threading
from pathlib import Path

SUBJECT_LIMIT = 80
WINDOW = 1024 * 1024  # bytes read from the end of the transcript
FINISHED_SHOWN = 10
ROWS_SECONDS = 3  # for the rows of a call whose subject is refused already; the registered timeout is 10
NO_SUCH_ROW = "Task not found"  # Claude Code's answer to a TaskUpdate of a task that is not there
DENIED = ("[devenv] Denied: this task subject is {n} characters (limit {limit}); a subject is sent to the model again "
          "with every task reminder. Nothing changed, the other fields of this call included. ")
# the way to send the call again: a TaskUpdate without a description of its own must read the saved one first
ADD_CUT_TEXT = ("Next: send this call again with two changes: a subject of at most {limit} characters (leave a margin, "
                "characters are easy to miscount), and the text you cut from the subject added at the end of "
                "\"description\". Keep every other field as it was.")
READ_FIRST = ("Next: read this task with TaskGet, then send this call again with two changes: a subject of at most "
              "{limit} characters (leave a margin, characters are easy to miscount), and a \"description\" made of the "
              "whole saved description followed by the text you cut from the subject (a description replaces the saved "
              "one). Keep every other field as it was.")
ROWS_DENIED = ("[devenv] Denied: the task list already holds {n} rows (limit {limit}); every row is sent to the model "
               "again with each task reminder. Nothing was created. ")
MAKE_ROOM = ("Next: take at least {k} rows off the list, and after those calls have returned, send this call again in "
             "a new message. Delete finished rows with TaskUpdate (status \"deleted\"). Fold the rows of one piece of "
             "work into one row. Move work that only waits into the file where this project keeps its remaining work "
             "(the lane ledger does not carry over to the next session). Before you delete any row, a finished one "
             "too, read it with TaskGet and save what that file does not hold. If it cannot wait, add it to the "
             "description of a related row with TaskUpdate (read the row with TaskGet first; a description replaces "
             "the saved one); with no related row, write it into that file as work to do now.")


class ArgumentError(Exception):
    pass


class NotCounted(Exception):
    """The rows cannot be counted; the text is a fixed kind of reason."""


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which would block the call
        raise ArgumentError(message)


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def failed(text):
    print(f"hook_tasks: {text}; call let through", file=sys.stderr)
    return 1


def items(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def reminder_rows(attachment):
    """{id: status} of a task reminder."""
    content = attachment.get("content")
    if not isinstance(content, list) or not all(isinstance(row, dict) and isinstance(row.get("id"), (str, int))
                                                and isinstance(row.get("status"), str)
                                                and isinstance(row.get("subject"), str) for row in content):
        raise NotCounted("the last task reminder has another shape")
    return {str(row["id"]): row["status"] for row in content}


def no_such_row(answer, content):
    """True when the answer to a deletion has a text and each one is NO_SUCH_ROW, letter for letter. A real answer has
    it as the error and as the content; an empty one of the two is no text."""
    texts = [answer if isinstance(answer, str) else answer.get("error") if isinstance(answer, dict) else None]
    texts += [block.get("text") for block in items(content)] if isinstance(content, list) else [content]
    texts = [text for text in texts if text]
    return bool(texts) and all(text == NO_SUCH_ROW for text in texts)


def apply_answer(rows, name, tool_input, answer, block):
    """Change `rows` ({id: status}) by the answer to one TaskCreate or TaskUpdate; an answer that is no object is a
    refused or failed call."""
    fields = answer if isinstance(answer, dict) else {}
    if name == "TaskCreate":
        task = fields.get("task")
        if isinstance(task, dict) and isinstance(task.get("id"), (str, int)):
            rows[str(task["id"])] = "pending"
        return
    row = str(tool_input.get("taskId"))
    if tool_input.get("status") == "deleted":
        if fields.get("success") is True or no_such_row(answer, block.get("content")):
            rows.pop(row, None)
    elif fields.get("success") is True and row in rows:
        change = fields.get("statusChange")
        if isinstance(change, dict) and isinstance(change.get("to"), str):
            rows[row] = change["to"]


def all_finished(rows):
    return bool(rows) and all(status == "completed" for status in rows.values())


def task_rows(records):
    """{id: status} of the rows the task list holds at the end of `records` (transcript records, oldest first), or
    None when that is not known (see the module text)."""
    records = [r for r in records if not r.get("isSidechain")]
    last = None
    for at, record in enumerate(records):
        attachment = record.get("attachment")
        if record.get("type") == "attachment" and isinstance(attachment, dict) \
                and attachment.get("type") == "task_reminder":
            last = at
    if last is None:
        return None
    rows, uses, answered = reminder_rows(records[last]["attachment"]), {}, set()
    if all_finished(rows):
        return None
    for at, record in enumerate(records):
        kind, message = record.get("type"), record.get("message")
        # the kind is looked at because records of another kind repeat the same calls
        for block in items(message.get("content")) if isinstance(message, dict) else []:
            if kind == "assistant" and block.get("name") in ("TaskCreate", "TaskUpdate"):
                uses[block.get("id")] = block["name"], block.get("input")
            elif kind == "user" and block.get("tool_use_id") in uses and block["tool_use_id"] not in answered:
                answered.add(block["tool_use_id"])  # an answer the record repeats, before a reminder too, counts once
                if at < last:
                    continue
                name, tool_input = uses[block["tool_use_id"]]
                apply_answer(rows, name, tool_input if isinstance(tool_input, dict) else {},
                             record.get("toolUseResult"), block)
                if all_finished(rows):
                    return None
    return rows


def transcript_rows(path):
    """task_rows of the last WINDOW bytes of the transcript at `path`."""
    if not isinstance(path, str):
        raise NotCounted("transcript_path is not a string")
    regular_open = load_sibling("devenv_state").regular_open  # a FIFO raises OSError instead of blocking
    try:
        with regular_open(path) as fh:
            start = max(0, fh.seek(0, 2) - WINDOW)
            fh.seek(start)
            text = fh.read().decode("utf-8", "replace")
    except (OSError, ValueError):  # ValueError: a NUL in the path
        raise NotCounted("transcript not readable") from None
    return task_rows(load_sibling("lane_ledger").parse_lines(text.split("\n"), start))


def row_limit(cwd, root):
    """`task_rows` from the user layer (under `root` when given), then the project layer of `cwd` (none outside git)."""
    rules = load_sibling("rules_layer")
    files = [Path(root) / rules.NEW_NAME if root is not None else rules.user_file()[0]]
    if isinstance(cwd, str) and Path(cwd).is_dir():
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None:
            files.append(rules.project_file(top, main_tree)[0])
    return rules.task_limits(files)[0]["task_rows"]


def rows_refusal(data, root):
    """(the refusal's text, what was judged) for a new task on a full list, or None."""
    if data.get("tool_name") != "TaskCreate" or data.get("agent_id") or "transcript_path" not in data:
        return None
    rows = transcript_rows(data["transcript_path"])
    if not rows:
        return None
    n, limit = len(rows), row_limit(data.get("cwd"), root)
    if n < limit:
        return None
    finished = [row for row, status in rows.items() if status == "completed"]
    shown = sorted((row for row in finished if row.isascii() and row.isdigit()), key=int)[:FINISHED_SHOWN]
    more = f" and {len(finished) - len(shown)} more" if len(finished) > len(shown) else ""
    named = f"Finished rows: {' '.join('#' + row for row in shown)}{more}. " if shown else ""
    return (ROWS_DENIED.format(n=n, limit=limit) + named + MAKE_ROOM.format(k=n - limit + 1),
            f"a task list of {n} rows")


def subject_refusal(data):
    """(the refusal's text, what was judged) for a subject over the limit, or None."""
    subject = data["tool_input"].get("subject")
    if not isinstance(subject, str):
        return None
    n = len(subject)
    if n <= SUBJECT_LIMIT:
        return None
    description = data["tool_input"].get("description")
    has_description = isinstance(description, str) and description.strip()
    way = READ_FIRST if data.get("tool_name") not in (None, "TaskCreate") and not has_description else ADD_CUT_TEXT
    return (DENIED + way).format(n=n, limit=SUBJECT_LIMIT), f"a task subject of {n} characters"


def rows_in_time(data, root):
    """rows_refusal for a call whose subject is refused already, or None when the rows cannot be counted or are not
    within ROWS_SECONDS: neither may lift that refusal (past its registered `timeout` the hook's answer is lost)."""
    found = []

    def count():
        try:
            found.append(rows_refusal(data, root))
        except Exception:  # the call is refused all the same
            pass

    worker = threading.Thread(target=count, daemon=True)
    worker.start()
    worker.join(ROWS_SECONDS)
    return found[0] if found else None


def lean_state(data, root):
    """The lean state while lean mode is on or unknown, or None while it is off."""
    status = load_sibling("devenv_state").lean_status(data.get("cwd"), data.get("session_id"), root=root, strict=True)
    unknown = status.get("scope") == "unknown"
    if not unknown and status.get("on") is not True:
        return None
    return status


def decide(data, root):
    """The hook's JSON answer for one PreToolUse input, or None to let the call through."""
    refusals = [subject_refusal(data)]
    if refusals[0] is None:
        try:
            refusals = [rows_refusal(data, root)]
        except Exception:
            if lean_state(data, root) is None:  # said only while lean mode is on
                return None
            raise
        if refusals[0] is None:
            return None
        status = lean_state(data, root)
    else:  # judged before the transcript is read
        status = lean_state(data, root)
        if status is not None:
            refusals += [r for r in [rows_in_time(data, root)] if r is not None]
    if status is None:
        return None
    # an unreadable state is judged as on (breaking the file must not end lean mode); the notice goes with the answer
    note = {"systemMessage": f"[devenv] lean state unknown ({status.get('error')}); {refusals[0][1]} "
                             "judged as if lean mode were on"} if status.get("scope") == "unknown" else {}
    return dict(note, hookSpecificOutput={"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": " ".join(text for text, _ in refusals)})


def main(argv=None):
    try:
        parser = Parser(prog="hook_tasks.py", description="devenv PreToolUse gate on task subjects and list length")
        parser.add_argument("--root", default=None, help="state folder for tests and replay only")
        args = parser.parse_args(argv)
    except ArgumentError:
        return failed("arguments not accepted (only --root DIR is)")
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (ValueError, RecursionError) as exc:  # UnicodeDecodeError is a ValueError
        return failed(f"stdin is not JSON ({type(exc).__name__})")
    except OSError as exc:
        return failed(f"stdin not read ({type(exc).__name__})")
    if not isinstance(data, dict) or not isinstance(data.get("tool_input"), dict):
        return failed("stdin is not a JSON object with a tool_input object")
    try:
        answer = decide(data, args.root)
    except NotCounted as exc:
        return failed(f"task rows not counted ({exc})")
    except Exception as exc:  # report every engine error; never exit 0 over it, never 2
        return failed(f"internal error ({type(exc).__name__})")
    if answer is not None:
        sys.stdout.write(json.dumps(answer) + "\n")  # ASCII escapes: a narrow locale cannot break the write
    return 0


if __name__ == "__main__":
    sys.exit(main())
