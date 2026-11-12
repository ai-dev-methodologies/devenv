#!/usr/bin/env python3
"""UserPromptSubmit hook: while lean mode is on, a full-answer keyword or a question lifts the report line cap
for that turn.

  hook_prompt.py [--root DIR]

Reads one UserPromptSubmit input (JSON object) on stdin. It acts only in a project or session where lean mode
is on (devenv_state.lean_status, strict, for the input's `cwd` and `session_id`); otherwise it passes with no
output. Text the user pasted (from a `<pasted_content ...>` line to the first `>` of its closing tag) is not read;
text after the closing tag on the same line is. A prompt that opens with a return notice or a teammate's message
is read only after the last closing tag of that kind (`</task-notification>`, `</teammate-message>`); an unclosed
one, or another session's message, is not read at all.

1. Keyword: the prompt holds a full-answer keyword -> `additionalContext` FULL_CONTEXT. Keywords are
   EN_KEYWORDS and KO_KEYWORDS, plus `- <keyword>` lines of `## lean-full-keywords` in the user layer
   (rules_layer.lean_full_keywords; `defaults: off` there drops the two default lists). English matching
   ignores case and needs word edges; a keyword with Korean letters matches with or without its spaces.
2. Question: no keyword, but the prompt ends with `?` (or the full-width question mark) or holds a word of
   EN_QUESTION_WORDS (word edges, case ignored) or KO_QUESTION_WORDS -> `additionalContext` QUESTION_CONTEXT.
   A Korean word directly followed by one of KO_DOING_ENDINGS (spaces allowed) does not count: those are
   the "go ahead with it" forms of the word for progress, an instruction rather than a question.
3. Anything else: no output.
The word lists live only here. Both checks are word matches, so they can misfire (a "status" field in an
instruction counts as a question); the cost of a miss is one turn without the line cap.

An unreadable lean state passes with one stderr line. `--root DIR` (tests and replay only; no environment
variable changes it) replaces the state folder for devenv_state; the user rules layer follows the home folder.
Exit codes: 0 with no output (pass) or one JSON object. Input that is not a JSON object with a `prompt`
string, or an internal error, prints one `hook_prompt: ...` line on stderr and exits 1: a non-blocking error,
so the prompt still goes to the model. Exit 2 is never used (it would block the prompt).

Limits:
- A notice block ends at the last closing tag of its kind, so a closing tag quoted inside a notice of another
  kind can end the block early (no case in real transcripts).
- User text between two notices of the same kind is dropped from the check (no case in real transcripts).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

EN_KEYWORDS = ("full report", "full answer", "status table")  # `in full` is left out: it also matches "paid in full"
KO_KEYWORDS = ("전체 보고", "전체 응답", "자세히", "진행 표")  # Korean input literals: full report, full answer, in detail, progress table
EN_QUESTION_WORDS = ("progress", "status", "remaining", "what's left", "what is left")
KO_QUESTION_WORDS = ("진행", "상태", "남은", "어디까지", "얼마나")  # Korean input literals: progress, state, remaining, how far, how much
KO_DOING_ENDINGS = ("해", "하", "시", "합")  # Korean input literals: verb endings of "go ahead with it"
QUESTION_MARKS = ("?", "\uff1f")
# Prompts nobody typed: a background return notice, a teammate's or another session's message. Their tags
# (`<status>`, `?` in a summary) must not read as a question that lifts the line cap. A notice block ends at the
# LAST closing tag of its kind: a notice's <result> may quote that tag, and a shortest match would end it there.
NOTICE_CLOSE = {"<task-notification>": "</task-notification>", "<teammate-message": "</teammate-message>"}
SESSION_MESSAGE = "Another Claude session sent a message"
HANGUL = re.compile(r"[\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]")
PASTED = re.compile(r"^<pasted_content\b[^\n]*\n.*?^</pasted_content\b[^\n>]*>?", re.M | re.S)
FULL_CONTEXT = ("[devenv lean] The user asked for a full answer: the lean report line caps do not apply to this "
                "turn. Answer in full, with the full table of remaining work.")
QUESTION_CONTEXT = ("[devenv lean] The user asked a question: the answer has no line cap. If the user asked about "
                    "progress, status or remaining work, answer with the full table of remaining work.")


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which would block the prompt
        raise ArgumentError(message)


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def warn(text):
    print(f"hook_prompt: {text}", file=sys.stderr)


def normalized(text):
    """Lower case, curly apostrophes made straight, whitespace runs made one space."""
    return " ".join(text.replace("\u2019", "'").replace("\u2018", "'").lower().split())


def has_word(text, word):
    """`word` (normalized) in `text` (normalized) with word edges; a word with Korean letters matches in the
    space-free forms instead."""
    word = normalized(word)
    if HANGUL.search(word):
        return word.replace(" ", "") in text.replace(" ", "")
    return re.search(r"(?<![a-z0-9])" + re.escape(word).replace(r"\ ", r"\s+") + r"(?![a-z0-9])", text) is not None


def korean_question_word(text):
    endings = "|".join(re.escape(e) for e in KO_DOING_ENDINGS)
    return any(re.search(re.escape(w) + r"(?!\s*(?:" + endings + "))", text) for w in KO_QUESTION_WORDS)


def is_question(raw, text):
    return (raw.rstrip().endswith(QUESTION_MARKS) or any(has_word(text, w) for w in EN_QUESTION_WORDS)
            or korean_question_word(text))


def typed_part(raw):
    """`raw` after the notice blocks it opens with, or None when nobody typed it (a notice with no closing tag of
    its kind, or another session's message)."""
    while True:
        raw = raw.lstrip()
        if raw.startswith(SESSION_MESSAGE):
            return None
        opener = next((tag for tag in NOTICE_CLOSE if raw.startswith(tag)), None)
        if opener is None:
            return raw
        end = raw.rfind(NOTICE_CLOSE[opener])
        if end < 0:
            return None
        raw = raw[end + len(NOTICE_CLOSE[opener]):]


def decide(data, root):
    """additionalContext text, or None to pass."""
    prompt = data.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("no prompt string")
    session = data.get("session_id") if isinstance(data.get("session_id"), str) else None
    status = load_sibling("devenv_state").lean_status(data.get("cwd"), session, root=root, strict=True)
    if status.get("scope") == "unknown":
        warn(f"lean state unreadable ({status.get('error')}); no full-answer check")
        return None
    if status.get("on") is not True:
        return None
    rules = load_sibling("rules_layer")
    added, keep, warns = rules.lean_full_keywords(rules.user_file()[0])
    for line in warns:
        warn(line)
    raw = typed_part(PASTED.sub("", prompt))
    if raw is None:  # a return notice or an agent's message reopened the turn, not the user
        return None
    text = normalized(raw)
    keywords = (list(EN_KEYWORDS) + list(KO_KEYWORDS) if keep else []) + added
    if any(has_word(text, k) for k in keywords):
        return FULL_CONTEXT
    if is_question(raw, text):
        return QUESTION_CONTEXT
    return None


def main(argv=None):
    try:
        parser = Parser(prog="hook_prompt.py", description="devenv UserPromptSubmit hook (lean full answers)")
        parser.add_argument("--root", default=None, help="state folder for tests and replay only")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        warn(str(exc))
        return 1
    try:
        data = json.loads(sys.stdin.read())
    except (ValueError, RecursionError) as exc:
        warn(f"stdin is not JSON ({type(exc).__name__}); prompt passed")
        return 1
    if not isinstance(data, dict):
        warn("stdin is not a JSON object; prompt passed")
        return 1
    try:
        text = decide(data, args.root)
    except ValueError as exc:
        warn(f"unexpected input ({exc}); prompt passed")
        return 1
    except Exception as exc:  # report every engine error; never exit 0 over it, never 2
        warn(f"internal error ({type(exc).__name__}: {exc}); prompt passed")
        return 1
    if text is not None:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}},
                         ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
