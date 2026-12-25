#!/usr/bin/env python3
"""UserPromptSubmit hook: while lean mode is on, a full-answer keyword or a question adds a note for that turn, and a
report phrase marks the turn as a report turn.

  hook_prompt.py [--root DIR]

Reads one UserPromptSubmit input (JSON object) on stdin. It acts only in a project or session where lean mode
is on (devenv_state.lean_status, strict, for the input's `cwd` and `session_id`); otherwise it passes with no
output. Text the user pasted (from a `<pasted_content ...>` line to the first `>` of its closing tag) is not read;
text after the closing tag on the same line is. A prompt that opens with a return notice, a teammate's message or
a subagent's message is read only after the last closing tag of that kind (`</task-notification>`,
`</teammate-message>`, `</agent-message>`); an unclosed one, or another session's message, is not read at all.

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
instruction counts as a question); the cost of a miss is one turn without the note.

Report turn: every prompt the user sent (anything but a prompt that opens with a notice, see below; pasted text
only and a blank prompt included, and whether lean mode is on or off) first removes this session's marker
`<state folder>/report-turn/<session_id>.json`. While lean mode is on the hook then writes it again ({"at": epoch
seconds, "written": UTC time}) when the typed text holds a report phrase: EN_REPORT_PHRASES (word edges, case ignored) or KO_REPORT_PHRASES (as
written, after whitespace runs are made one space; in a three-word phrase one letter of KO_INNER_PARTICLES may follow
the inner word; a phrase directly followed by a Korean letter counts only when that letter is one of
KO_REPORT_FOLLOWERS, so a longer word that starts with the phrase does not). A report phrase
adds REPORT_CONTEXT. The marker is never touched by a prompt that opens with a return notice or an agent's
message, so the turn a delegated table arrives in stays a report turn. hook_read.py reads the marker: while it is
less than 60 minutes old, the main thread's Reads are limited to the session's resume read plan. A
session id outside `^[A-Za-z0-9_-]{1,128}$` gets no marker. A marker that cannot be removed or written costs one
stderr line; the prompt still passes. These phrases are separate from the full-answer keywords.

Full-text turn: a prompt that asks for a text itself (TEXT_PHRASES with no NOT_WORDS in the 20 characters before it, or
TEXT_PHRASES_KO with no NOT_WORDS_KO, the Korean "do not", in the 12 characters after it, both only in the sentence of
the phrase) writes a second marker, `<state folder>/report-turn/<session_id>.full.json`, removed and left alone by the
same prompts as the first. While it is less than 60 minutes old, a text a subagent wrote comes under the general limits
only: no digest and no part limit (lane_text.py, hook_bash.py, hook_read.py). The hook's output does not change, and
neither the full-answer keywords nor the report phrases write this marker.

Lean mode is on by default (off only where the user recorded `on: false`). An unreadable lean state is judged as on,
with one stderr line. `--root DIR` (tests and replay only; no environment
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
import time
from pathlib import Path

EN_KEYWORDS = ("full report", "full answer", "status table")  # `in full` is left out: it also matches "paid in full"
KO_KEYWORDS = ("전체 보고", "전체 응답", "자세히", "진행 표")  # Korean input literals: full report, full answer, in detail, progress table
EN_QUESTION_WORDS = ("progress", "status", "remaining", "what's left", "what is left")
KO_QUESTION_WORDS = ("진행", "상태", "남은", "어디까지", "얼마나")  # Korean input literals: progress, state, remaining, how far, how much
KO_DOING_ENDINGS = ("해", "하", "시", "합")  # Korean input literals: verb endings of "go ahead with it"
QUESTION_MARKS = ("?", "\uff1f")
# Prompts nobody typed: a background return notice, a teammate's or another session's message. Their tags
# (`<status>`, `?` in a summary) must not read as a question or a report phrase. A notice block ends at the
# LAST closing tag of its kind: a notice's <result> may quote that tag, and a shortest match would end it there.
NOTICE_CLOSE = {"<task-notification>": "</task-notification>", "<teammate-message": "</teammate-message>",
                "<agent-message": "</agent-message>"}  # a subagent's SendMessage to main (measured, leanfix task 5)
SESSION_MESSAGE = "Another Claude session sent a message"
HANGUL = re.compile(r"[\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]")
PASTED = re.compile(r"^<pasted_content\b[^\n]*\n.*?^</pasted_content\b[^\n>]*>?", re.M | re.S)
EN_REPORT_PHRASES = ("full table", "full plan report", "full plan table", "full report")
KO_REPORT_PHRASES = ("전체 표", "전체표", "전체 계획 보고", "전체 계획 표", "전체 계획표", "전체 보고")  # Korean input literals: full table, full plan report, full plan table, full report
KO_REPORT_FOLLOWERS = "를은는이가도만로좀와과에의해하줘주"  # Korean input literals: particles and verb starts allowed right after a phrase
KO_INNER_PARTICLES = "을를의"  # Korean input literals: one particle allowed after an inner word of a three-word phrase
# The words that ask for a text itself: for this turn the digest and the part limit of lane_text.py stay out of the way.
TEXT_PHRASES = ("full text", "verbatim")
TEXT_PHRASES_KO = ("전문 보여", "전문을 보여", "전문 그대로", "원문 그대로", "통째로 보여")  # Korean input literals
NOT_WORDS = r"\b(?:do not|don't|never|without)\b"  # in the NOT_BEFORE characters before a TEXT_PHRASES phrase
NOT_WORDS_KO = r"지\s?(?:마|말|않)"  # Korean input literals: "do not", in the NOT_AFTER characters after a phrase
NOT_BEFORE, NOT_AFTER = 20, 12
# What ends the sentence they are read in: a mark, its full-width form, a new line. The dot of `a.md` ends none.
SENTENCE_END = re.compile("\\.(?![a-z0-9])|[?!,;\\n\u3002\uff0e\uff1f\uff01\uff0c\uff1b]")
SESSION_NAME = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
REPORT_TURN = "report-turn"  # folder under the state folder; hook_read.py reads the same name
REPORT_MARK, TEXT_MARK = ".json", ".full.json"  # a session's two markers in it; lane_text.full_turn reads the second
FULL_CONTEXT = ("[devenv lean] The user asked for a full answer: give the full table of remaining work without "
                "shortening it, but do not build it by reading sources, handoff files or return cards here. Have a "
                "subagent that can write files build the table (a file plus its first lines and path when it is "
                "over 30 lines) and print the table it returns as it is; ask the same agent again for a missing "
                "item.")
REPORT_CONTEXT = (FULL_CONTEXT + " This is a report turn: the main thread's Reads outside the /resume-handoff read "
                  "plan are refused until the user's next message.")
QUESTION_CONTEXT = ("[devenv lean] The user asked a question: answer short and complete, conclusion first. When the "
                    "answer needs the full table of remaining work, print the table a subagent built rather than "
                    "reading sources here.")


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


def korean_phrase(phrase):
    """A pattern for a Korean report phrase: its words as written, with one KO_INNER_PARTICLES letter allowed after
    each inner word (not after the first), so a three-word phrase also matches with an object or possessive particle
    before its last word, while a two-word phrase (whose first word is the whole) stays exact."""
    words = phrase.split(" ")
    pattern = re.escape(words[0])
    for n, word in enumerate(words[1:], 1):
        pattern += (f"[{KO_INNER_PARTICLES}]?" if n > 1 else "") + " " + re.escape(word)
    return pattern


def has_report_phrase(text):
    """True when `text` (normalized) holds a report phrase (EN_REPORT_PHRASES, KO_REPORT_PHRASES)."""
    if any(re.search(r"(?<![a-z0-9])" + re.escape(p).replace(r"\ ", r"\s+") + r"(?![a-z0-9])", text)
           for p in EN_REPORT_PHRASES):
        return True
    for phrase in KO_REPORT_PHRASES:
        for m in re.finditer(korean_phrase(phrase), text):
            after = text[m.end():m.end() + 1]
            if not HANGUL.match(after) or after in KO_REPORT_FOLLOWERS:
                return True
    return False


def has_text_phrase(raw):
    """True when `raw` asks for a text itself: a TEXT_PHRASES phrase (word edges) with no NOT_WORDS close before it, or
    a TEXT_PHRASES_KO phrase, with or without its space, with no NOT_WORDS_KO close after it, both in the phrase's own
    sentence (SENTENCE_END)."""
    text = "\n".join(filter(None, map(normalized, raw.splitlines())))  # normalized alone would drop the new lines
    english = (m.start() for p in TEXT_PHRASES
               for m in re.finditer(r"(?<![a-z0-9])" + p.replace(" ", r"\s") + r"(?![a-z0-9])", text))
    korean = (m.end() for p in TEXT_PHRASES_KO for m in re.finditer(p.replace(" ", r"\s?"), text))
    return (any(not re.search(NOT_WORDS, SENTENCE_END.split(text[max(0, at - NOT_BEFORE):at])[-1]) for at in english)
            or any(not re.search(NOT_WORDS_KO, SENTENCE_END.split(text[at:at + NOT_AFTER])[0]) for at in korean))


def marker_path(session, root, mark=REPORT_MARK):
    """This session's report-turn marker (TEXT_MARK: its full-text marker), or None for a session id outside
    SESSION_NAME."""
    if not isinstance(session, str) or not SESSION_NAME.fullmatch(session):
        return None
    folder = Path(root) if root is not None else load_sibling("devenv_state").default_root()
    return folder / REPORT_TURN / f"{session}{mark}"


def clear_report_turn(session, root):
    """Remove this session's report-turn and full-text markers (a missing one is fine)."""
    for mark in (REPORT_MARK, TEXT_MARK):
        path = marker_path(session, root, mark)
        if path is None:
            return
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            warn(f"report-turn marker not removed ({type(exc).__name__}: {exc})")


def write_report_turn(session, root, mark=REPORT_MARK):
    """Write this session's report-turn marker (TEXT_MARK: its full-text marker) ({"at": epoch seconds, "written": UTC
    time})."""
    path = marker_path(session, root, mark)
    if path is None:
        return
    state = load_sibling("devenv_state")
    try:
        state.write_json(path, {"at": time.time(), "written": state.now_utc()})
    except OSError as exc:
        warn(f"report-turn marker not written ({type(exc).__name__}: {exc})")


def decide(data, root):
    """additionalContext text, or None to pass."""
    prompt = data.get("prompt")
    if not isinstance(prompt, str):
        raise ValueError("no prompt string")
    session = data.get("session_id") if isinstance(data.get("session_id"), str) else None
    cleaned = PASTED.sub("", prompt)
    raw = typed_part(cleaned)
    notice = cleaned.lstrip().startswith(tuple(NOTICE_CLOSE) + (SESSION_MESSAGE,))
    if not notice or (raw is not None and raw.strip()):  # the user sent it (pasted text only and blank included, lean
        clear_report_turn(session, root)  # on or off): the report turn ends; a notice alone keeps it
    status = load_sibling("devenv_state").lean_status(data.get("cwd"), session, root=root, strict=True)
    unknown = status.get("scope") == "unknown"
    if unknown:  # judged as on: breaking the state file must not end lean mode
        warn(f"lean state unreadable ({status.get('error')}); judged as if lean mode were on")
    if not unknown and status.get("on") is not True:
        return None
    rules = load_sibling("rules_layer")
    added, keep, warns = rules.lean_full_keywords(rules.user_file()[0])
    for line in warns:
        warn(line)
    if raw is None or not raw.strip():  # a notice reopened the turn (the marker stays), or nothing was typed
        return None
    text = normalized(raw)
    if has_text_phrase(raw):
        write_report_turn(session, root, TEXT_MARK)
    if has_report_phrase(text):
        write_report_turn(session, root)
        return REPORT_CONTEXT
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
    load_sibling("devenv_state").utf8_stdin()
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
