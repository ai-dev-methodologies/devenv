#!/usr/bin/env python3
"""PreToolUse hook for TaskCreate and TaskUpdate: while lean mode is on, refuse a task subject over 80 characters.

  hook_tasks.py [--root DIR]

Claude Code sends every task's subject to the model again with each task reminder, so a long one is paid for many
times. The hook reads one PreToolUse input (JSON object, UTF-8) on stdin and judges the calls of the main thread and
of subagents alike (they share the list).
- `tool_input.subject` is a string of more than SUBJECT_LIMIT characters (code points, counted as sent) while lean
  mode is on (devenv_state.lean_status, strict, for the input's `cwd` and `session_id`): `permissionDecision: deny`,
  whatever other fields the call has. The refused call changes nothing; the same call with a shorter subject passes.
  The input is never rewritten. The reason is DENIED and one way to send the call again: READ_FIRST for a call other
  than TaskCreate whose `description` is not a string with more than blanks (a description replaces the saved one),
  ADD_CUT_TEXT for every other call, one without a `tool_name` included.
- Any other call (no subject, a shorter one, one that is not a string, lean mode off): no output.
Lean mode is asked for only when the subject is over the limit. An unreadable lean state is judged as on, and the
refusal then carries a `systemMessage` that says so.

`--root DIR` (tests and replay only) replaces the lean mode state folder. No environment variable changes it.
Exit: 0 decided (refused or not). 1 for input that is not a JSON object with a `tool_input` object, a bad argument or
an internal error, with one `hook_tasks: ...` line on stderr that holds neither the subject nor the exception's text:
a non-blocking error, so the call goes ahead. Exit 2 is never used (it would block the call).

Limits: a long subject already saved stays as it is, and a hook that outruns its registered `timeout` (10 seconds)
lets the call through.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

SUBJECT_LIMIT = 80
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


class ArgumentError(Exception):
    pass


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


def decide(data, root):
    """The hook's JSON answer for one PreToolUse input, or None to let the call through."""
    subject = data["tool_input"].get("subject")
    if not isinstance(subject, str):
        return None
    n = len(subject)
    if n <= SUBJECT_LIMIT:
        return None
    status = load_sibling("devenv_state").lean_status(data.get("cwd"), data.get("session_id"), root=root, strict=True)
    unknown = status.get("scope") == "unknown"
    if not unknown and status.get("on") is not True:
        return None
    # an unreadable state is judged as on (breaking the file must not end lean mode); the notice goes with the answer
    note = {"systemMessage": f"[devenv] lean state unknown ({status.get('error')}); a task subject of {n} characters "
                             "judged as if lean mode were on"} if unknown else {}
    description = data["tool_input"].get("description")
    has_description = isinstance(description, str) and description.strip()
    way = READ_FIRST if data.get("tool_name") not in (None, "TaskCreate") and not has_description else ADD_CUT_TEXT
    return dict(note, hookSpecificOutput={"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": (DENIED + way).format(n=n, limit=SUBJECT_LIMIT)})


def main(argv=None):
    try:
        parser = Parser(prog="hook_tasks.py", description="devenv PreToolUse gate on the length of a task subject")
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
    except Exception as exc:  # report every engine error; never exit 0 over it, never 2
        return failed(f"internal error ({type(exc).__name__})")
    if answer is not None:
        sys.stdout.write(json.dumps(answer) + "\n")  # ASCII escapes: a narrow locale cannot break the write
    return 0


if __name__ == "__main__":
    sys.exit(main())
