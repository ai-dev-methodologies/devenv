#!/usr/bin/env python3
"""Return gate for subagents: a reply longer than `return_lines` lines or `return_chars` characters, or one without a
mark that says how its results were checked, goes back once to be rewritten; the full reply is saved first.

Two hook points, one rule (count_lines over the reply text, blank lines included; count_chars, Python characters after
`\r\n` and `\r` become `\n`; the mark check below; at the stop point a definition can ask for a smaller core, the
core check below):
  hook_return.py stop [--root DIR]
      SubagentStop. Reads `last_assistant_message`. Blocks with {"decision": "block", "reason": ...} when
      the reply is too long. Passes when `stop_hook_active` is true (so it blocks at most once), when
      `agent_type` is empty (missing or not text) and the `customAgentType` of its meta file (meta_type) names no
      installed definition (internal agents; a meta type that does is judged as that type for length, marks and
      the pointer), and when the reply field is missing: in auto permission
      mode the report goes through the SubagentHandback tool, SubagentStop carries no reply and a block
      there is discarded, so the `handback` point below does the work.
  hook_return.py handback --data DIR [--root DIR]
      PreToolUse on SubagentHandback. Reads `tool_input.message` and denies a too long report once per
      `agent_id`; the subagent then calls the tool again. The once-only marker is DIR/handback/<agent_id>
      (DIR is the plugin data folder) holding {"session_id", "agent_id"} of the denial; a marker there with
      other content (one planted before the first report, another session's) is written over and that call is
      denied, so only this gate's own denial lets the retry pass. A marker place that is a FIFO, socket, device or
      link (seen with lstat) is removed and made again as a new file, and the call denied; a folder there is left
      alone and the call is not denied (one stderr line). When the marker cannot be written or read the
      call is not denied, so a broken data folder can never deny every retry. The PreToolUse guard (hook_read.py)
      refuses tool calls that write the handback folder.

Mark check: while lean mode is on, a reply from a type whose definition (found as can_write finds it; a teammate's
agent type is its lane name, so the `customAgentType` of its meta file is tried when the type finds none) has
`(unverified)` in its `## Return` section must hold at least one of METHOD_MARKS or KO_METHOD_MARKS; a reply without any
goes back once like a long one. Not checked: other types, a definition that cannot be read, and a review
definition's verdict-file reply (a section with the VERDICT_RULE: any line 1, the `H n · M n · L n` line, the verdict
line when the section has VERDICT_LINE_RULE, a path line of at most three words ending in .md, then at most two lines),
and only when that path names an existing regular file with `-verdict` in its file name: taken as it is when absolute,
else from the input `cwd` (a relative path without a usable `cwd` does not resolve), seen with os.stat (a link is
followed, the file is never opened); any error there counts as no file, so the reply is checked like any other. A reply
over a layer or pointer limit goes back anyway: for it the exemption is not tried and no path is stat'ed, so a stat
that hangs cannot let it through, and it is checked for marks like any other. For a reply over the core limit alone
(below) the exemption is tried. Lines are not checked one by one. Length and mark go back together in one request that names each.

Pointer check: while lean mode is on, a reply from a type whose definition has POINTER_RULE in its `## Return` section
(the implementers; the type name is not read) is a pointer when a line starts with `return file:` once stripped
(lower case; a bullet, other case or text before it is not such a line; markdown is not read, so a line inside a
fence counts). A pointer is limited to POINTER_LINES lines and POINTER_CHARS characters, or the layer limits when
those are smaller; a reply without the line, and every other type, keep the layer limits (but see the core check).
Without a length hit the pointer goes back when more than one line starts with `return file:`, or when the path
(spaces, one method mark at
its end, then backticks and quotes around it stripped) is not a non-empty regular file: taken as it is when
absolute, else from the input `cwd` (a relative path without a usable `cwd` does not resolve), seen with os.stat (a link is followed, the file is never
opened, a file outside `cwd` counts); any error there counts as no file. With a length hit no path is stat'ed, so the
rewritten pointer that passes on `stop_hook_active` is never checked for its path. Every reason goes back in one
request. A length hit of a pointer writes the send-back record below like any other; a send-back for the path or the
second line alone writes none. Whether the file holds this round's return is not checked.

Core check (the stop point only): while lean mode is on, a saved reply that is neither a pointer nor a peer handoff
turn's, from a type whose definition sets the frontmatter key CORE_KEY to CORE_VALUE (core_rule; the type name and the
definition's body are not read for it), is limited to CORE_CHARS characters, or to `return_chars` when that is smaller;
its line limit stays `return_lines`. Without the key, or with another value, the layer limits stay. A reply that could
not be saved keeps the layer limits: what a core leaves out would be nowhere. A peer handoff turn has its own limits
(below). A type without the pointer rule makes no pointer, so its reply with a `return file:` line has this limit and no path check. The mark and evidence checks go by
the layer limits: a reply over the core limit alone keeps the verdict-file exemption and has its evidence checked, and
both reasons go back in one request. The handback point keeps the layer limits: it denies an agent once in the
session, and a denial used on a reply of 1,500 characters would let the later, longer ones pass.

Evidence check (the stop point only): a stop with `stop_hook_active` false whose reply the judgement above lets
through or sends back for the core limit alone (no peer handoff turn, no layer length, mark or pointer hit) and that
is a verdict-file reply (the mark check's exemption: a type found as above whose `## Return` section has `(unverified)` and VERDICT_RULE, its path line naming
an existing `-verdict` file) has its verdict file read (a regular file of at most SAVE_MAX bytes, UTF-8, not a
`-structure` key). When its line 2 says H 1 or more, the reply goes back when the lines in the definitions' shape
`{H, …}` (review_rounds.evidence_lines, the one reader of that shape) are not as many as that H, or one of them
holds no evidence field (evidence_reason: the line numbers and the counts, never the verdict's words). A verdict file
that cannot be read or has no count line, or a review_rounds that cannot be loaded, is not checked. A stop with
`stop_hook_active` true passes as before, so a chain of stops sends back at most once: a reply sent back for a layer
or pointer limit, marks or the pointer is not checked for evidence, and one over the core limit alone goes back with
both reasons in one request. `review record` writes line 2 as it is, so an H the lane leaves
without a field counts as H. The handback point does not run this check.

Peer handoff turn (the stop point only): while lean mode is on (an unreadable lean state keeps the usual judgement),
a teammate's reply (its meta file, found as agent_def.meta_type finds it, has `taskKind` TEAMMATE) with no line
starting with `return file:` is checked against the teammate's transcript (agent_transcript_path, else
subagents/agent-<agent_id>.jsonl in the folder of transcript_path without .jsonl): its last PEER_TAIL bytes, the first
line dropped when the read starts inside the file. A boundary record is a `user` record whose content is text, or a
list holding a block that is not a tool result. This turn is every record after the first `assistant` record with
stop_reason end_turn met reading back from the end once a boundary record has been passed. A known peer is a
SendMessage recipient (a `tool_use` block of an `assistant` record; a trailing ` [ref]` and spaces dropped) in the
read part other than MAIN_NAMES. The turn is a peer handoff turn only when all of these hold: this turn is in the read
part; no line in it is BAD (lines split on `\n` only, a blank line is BAD) and no `user` record in it has another
shape; every boundary record in it holds `teammate-message` tags and only whitespace outside them (text blocks of a
list read the same way, tool results not read, any other block refused; as many opening as closing tags; the tag name
and its attributes read by their exact names), each tag with exactly one `teammate_id`, a known peer; every
SendMessage in it names a recipient, none goes to MAIN_NAMES (its last message may be part of a report to the main
session), and each has a tool result, matched by its tool_use id, that did not fail (`is_error` true, or the
record's toolUseResult with `success` false); a SendMessage to a known peer follows the last boundary record; and an end_turn record with text after that record, when already
written, says the reply (both with spaces folded). Such a reply is judged for length only, against
`peer_return_lines` and `peer_return_chars` (rules_layer.peer_limits, or `return_lines` and `return_chars` when those
are smaller); one over them goes back once asking for whom it handed what, with the main session's matters sent to it
by SendMessage and the `full text: <path>` line, and the save, the send-back record and `stop_hook_active` work as for
any length hit. Every other case is judged as before; a teammate whose transcript cannot be found or read gives one
stderr line of fixed words. The handback point never does this.

Masking: before saving, both points mask the reply once (masked_reply: check_handoff.redact with narrow_keys, loaded
there and not at the top), found in the reply as it came with no BEGIN paired with an END: the value of each provider
token form (check_handoff.SECRET_PATTERNS, a line holding EXAMPLE included), each private key BEGIN or END marker (the
rest of its line stays), and after the first BEGIN marker each base64 part of 40 or more characters holding an upper
case letter, a lower case letter and a digit, plus the only base64 part of the line right after such a part's line.
Line ends and the line count stay. The saved reply and the return record's head are the masked text (the head masked
once more after its invisible characters are dropped); the length check, the mark and pointer checks, every send-back
and SAVE_MAX judge the reply as it came. When lines changed, one stderr line gives their number (never a value) and the
return record carries it (`masked`). When masking cannot be loaded or raises, one stderr line says so, nothing is saved
(the send-back record is still taken), the return record carries a fixed head and the mask-failed note (`save_note`),
and the reply is judged as it would be, but without the core limit (the core check).

Saved replies: in every project, lean mode on, off or unreadable, both points write the masked reply text to
`<state folder>/returns/<session_id>/<agent_id>-<n>.md` (n the first free number from 1; folders 0o700, the file 0o600
and only ever a new file) before judging, within the limits or not. Nothing is saved, and the judgement goes on without the
core limit and with one stderr line, for an id outside SAFE_ID, a reply over SAVE_MAX bytes as it came, a `returns` or session place that is not a real
folder, a failed write, or a failed masking. Each save removes at most PRUNE_MAX saved replies older than KEEP_SECONDS: regular files named
`<agent_id>-<n>.md` or `<agent_id>-<n>-rewrite.md` directly in a real session folder (no link is followed or removed).
A send-back for length names the saved path and asks for a `full text: <path>` line.
Right before either point sends a reply back for length (a line or character hit; a send-back for marks alone writes
none, so the marked full reply saves under the plain name) it writes an empty record `<agent_id>.sent-back` (0o600) in
the session folder; one already there that is not a folder is left as it is, and a folder there or a failed write gives one stderr
line (`send-back record not written`) while the send-back still goes out. The agent's next save at either point, with
an id inside SAFE_ID, first removes that record (only when `returns` and the session place are real folders, seen with
lstat; a link or FIFO there is removed, never followed or opened) and then saves as `<agent_id>-<n>-rewrite.md`, so
review_rounds.py never copies the rewrite as a verdict. The record is taken even when the reply is over SAVE_MAX and
not saved. A record place that is a folder, or any other failed removal, gives one stderr line (`send-back record not
removed`) and the plain name. n is the first number from 1 for which neither `<agent_id>-<n>.md` nor
`<agent_id>-<n>-rewrite.md` exists.

Return records: every reply either point takes (a pass, the pass with an unreadable lean state included; never a
send-back or a denial) adds one return record to the lane ledger of the input `cwd`'s project, lean mode on or off
(taken, lane_ledger.record_return: an id the engine makes, the agent id, the head of the masked reply, the saved path
or null, `masked` and `save_note`), so the main session's Stop hook shows that return once (lane_ledger.py). Nothing is written without a UUID
session id, a usable agent id or a `cwd` folder; a record that cannot be written gives one stderr line and the reply
is taken as it would be. The decision and the output do not change.

Both points judge only while lean mode is on for the input `cwd` and `session_id` (devenv_state.lean_status, strict:
on by default, off only where the user recorded `on: false`); they save the reply (above) in every project either way.
An unreadable lean state is judged as on: the hook saves the reply, judges it as with lean mode on and adds a
`systemMessage` warning to its answer (a pass, a send-back or a denial).
The limits come from rules_layer.limits (user layer, then project layer; defaults 30 lines and 2500 characters).
While developer mode is on, each reply judged here leaves one line with its reason codes (usage_log.verdict) once the
answer is out; a subagent's reply let through because `stop_hook_active` is true is a `pass` line with `retry`, and so
is every report let through at the handback point once this gate denied one of the same agent in the session
(denied_before: the marker is never removed, so a later report on another matter counts too).

`--root` (tests and replay only) replaces the state folder for devenv_state, events.record and the saved replies; no
environment variable changes it. A broken stdin JSON passes. Usage errors and engine errors exit 1, never
0 (that would hide a broken registration) and never 2 (that would block the subagent or the tool).
Deliberate shortcut: markers are never pruned (one small file per subagent that was denied); prune by age
if the handback folder ever grows past a few thousand files.
Deliberate shortcut: send-back records are never pruned (one empty file per send-back whose agent never saved again,
at most one per agent in a session folder); remove them by age if `returns/` ever holds thousands of `.sent-back`
files.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

EXIT_ERROR = 1
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
HANDBACK_TOOL = "SubagentHandback"
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
RETURNS = "returns"  # <state folder>/returns/<session_id>/<agent_id>-<n>.md; hook_read.py guards the folder
SAVED_NAME = re.compile(r"[A-Za-z0-9_-]{1,128}-[0-9]+(-rewrite)?\.md")  # review_rounds.SAVED_PARTS is the same shape
REWRITE = "-rewrite"  # <agent_id>-<n>-rewrite.md: the reply saved right after this gate sent the agent back
SENT_BACK = ".sent-back"  # <state folder>/returns/<session_id>/<agent_id>.sent-back: empty, until the agent's next save
SAVE_MAX = 1024 * 1024  # a reply over this many bytes is not saved
KEEP_SECONDS = 14 * 24 * 3600  # saved replies older than this are removed
PRUNE_MAX = 50  # saved replies removed per save at most
METHOD_MARKS = ("(ran)", "(reran)", "(read)", "(inferred)", "(unverified)")
KO_METHOD_MARKS = ("(실행)", "(재실행)", "(판독)", "(추정)", "(미확인)")  # Korean input literals: ran, reran, read, inferred, unverified
# A review definition's `## Return` rule for the verdict file, and the words of the one that returns a verdict line too
VERDICT_RULE, VERDICT_LINE_RULE = "`Verdict file: <path>`", "the verdict line and the path"
COUNT_LINE = re.compile(r"H \d+ · M \d+ · L \d+")
# The implementers' `## Return` rule for a pointer reply, its limits, and the line that names the return file
POINTER_RULE = "a pointer of at most 8 lines and 1,200 characters"
POINTER_LINES = 8
POINTER_CHARS = 1200
RETURN_FILE = "return file:"
# The definition's frontmatter key that turns the core check on, the only value it takes, and the character limit
CORE_KEY, CORE_VALUE = "devenv-return-core", "1200"
CORE_CHARS = 1200
# The peer handoff turn: a teammate's meta `taskKind`, the main session's names as a recipient and a sender, the bytes
# of the transcript read from its end, the message tags, and the opening words of its rewrite request
TEAMMATE = "in_process_teammate"
MAIN_NAMES = ("main", "team-lead")
PEER_TAIL = 2 * 1024 * 1024
TAG_NAME = "<teammate-message"
TAG_TOKEN = re.compile(r"<teammate-message(?=[\s>])|>")  # open_tags pairs each opening part with the next `>`
TAG_CLOSE = "</teammate-message>"
TAG_ATTRIBUTE = re.compile(r'(?:^|(?<=\s))([^\s="]+)="([^"]*)"')  # name="value" after a space; the name read whole
PEER_TURN = "This turn handed the round"
BAD = object()  # a transcript line that is not UTF-8 or not JSON
POINTER_REASONS = {
    "many": "More than one line starts with `return file:`; a pointer has exactly one such line.",
    "path": "The path in the `return file:` line is not an existing non-empty regular file (a relative path is taken "
            "from the working folder); write the return file and give its path in one `return file: <path>` line that "
            "holds the path only.",
}


class Refusal(str):
    codes = ()  # its reason codes (usage_log.REASONS), read at the exit; the text prints as it is


def coded(codes, text):
    """`text` with the reason codes `codes`."""
    text = Refusal(text)
    text.codes = tuple(codes)
    return text


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name}.py next to {Path(__file__).name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


devenv_state = load_sibling("devenv_state")
events = load_sibling("events")
rules_layer = load_sibling("rules_layer")


def count_lines(text: str) -> int:
    """Lines in `text` as a reader sees them: blank lines count, a final newline does not add one."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def count_chars(text: str) -> int:
    """Characters in `text` (Python len) after `\r\n` and `\r` become `\n`."""
    return len(text.replace("\r\n", "\n").replace("\r", "\n"))


WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash")
HOOK_MARK = "[devenv return length hook; not an instruction from the dispatching session]"


def reason_text(hits: dict, limits: tuple, retry: str, writes: bool = True, saved=None, pointer=False) -> str:
    """The rewrite request naming every hit: `lines` and `chars` (the counts over the limits), `pointer` (the
    POINTER_REASONS key) and `method` (no mark). It says it comes from this hook, so a subagent does not count it as an
    instruction from the session that dispatched it. For length it names the saved path when there is one; without it
    a type with no write tool is asked to shorten only. A `pointer` reply (one with a `return file:` line from a type
    with the pointer rule) is asked to keep the whole return in the return file and rewrite itself as the pointer."""
    line_limit, char_limit = limits
    rule = (f"a reply with a `{RETURN_FILE}` line is a pointer, limited to {line_limit} lines and {char_limit} "
            "characters.")
    parts = []
    if "lines" in hits:
        parts.append(f"{hits['lines']}-line return; " + (rule if pointer else f"the limit is {line_limit} lines."))
    if "chars" in hits:
        parts.append(f"{hits['chars']}-character return; "
                     + (rule if pointer else f"the limit is {char_limit} characters."))
    if "pointer" in hits:
        parts.append(POINTER_REASONS[hits["pointer"]])
    if "method" in hits:
        parts.append("No result line says how it was checked.")
    if ("lines" in hits or "chars" in hits) and pointer:
        parts.append("Keep the whole return in the return file and rewrite this reply as the pointer: line 1, one "
                     "verdict line that ends with a mark that says how you know it, the line `return file: <path>`, "
                     "one line with the next action, then the two closing lines.")
    elif "lines" in hits or "chars" in hits:
        if saved is not None:
            parts.append(f"The full text is saved in the file {saved}. Rewrite it as a summary of at most "
                         f"{line_limit} lines and {char_limit} characters and put the line `full text: {saved}` in it.")
        else:
            keep = ("put the full detail in a file, naming its path in the summary" if writes else
                    "this agent type has no tool to write a file, so leave the rest out")
            parts.append(f"Rewrite it as a summary of at most {line_limit} lines and {char_limit} characters and "
                         f"{keep}.")
    if "method" in hits:
        parts.append("End each result line (what changed, was checked, was found or was judged) with how it was "
                     "checked: " + ", ".join(METHOD_MARKS[:-1]) + f" or {METHOD_MARKS[-1]}.")
    codes = [("pointer-" if pointer and name != "method" else "") + (hits[name] if name == "pointer" else name)
             for name in hits]
    return coded(codes, f"{HOOK_MARK} {' '.join(parts)} {retry}")


def resolved(payload):
    """agent_def's answer for the input's agent type (a dict), or None without a type or when it cannot be read. A
    teammate's agent type is its lane name: when that finds no definition, the `customAgentType` of its meta file
    (meta_type) is looked up once more."""
    found = definition(payload.get("agent_type"), payload)
    if isinstance(found, dict) and found.get("found"):
        return found
    custom = meta_type(payload)
    other = definition(custom, payload) if custom is not None else None
    return other if isinstance(other, dict) and other.get("found") else found


def meta_type(payload):
    """The `customAgentType` text of this agent's meta file, or None (agent_def.meta_type, shared with hook_read). An
    agent_def that cannot be loaded gives None, as definition() does."""
    try:
        return load_sibling("agent_def").meta_type(payload)
    except Exception:  # an unloadable agent_def: no answer, as definition() gives
        return None


def definition(kind, payload):
    """agent_def's answer for one agent type name (see resolved)."""
    if not (isinstance(kind, str) and kind.strip()):
        return None
    try:
        ad = load_sibling("agent_def")
        claude = Path.home() / ".claude"
        cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) and Path(payload["cwd"]).is_dir() else "."
        found, _ = ad.resolve(kind.strip(), ad.local_definitions(Path(cwd).resolve(), claude), claude, {})
    except Exception:  # an unreadable definition: no answer
        return None
    return found if isinstance(found, dict) else None


def can_write(payload, found=False) -> bool:
    """False only when the agent type resolves to a definition whose `tools` list has no write tool (no `tools`
    key means every tool). Any doubt counts as able to write. `found` is resolved(payload) when the caller has it."""
    found = resolved(payload) if found is False else found
    tools = found.get("tools") if isinstance(found, dict) and found.get("found") else None
    if tools is None:
        return True
    names = tools if isinstance(tools, list) else re.split(r"[,\s]+", str(tools))
    return any(str(n).strip().split("(")[0] in WRITE_TOOLS for n in names)


def return_section(found):
    """The `## Return` section of the resolved definition, or None when it cannot be read or has none."""
    if not (isinstance(found, dict) and found.get("found") and isinstance(found.get("path"), str)):
        return None
    try:
        text = devenv_state.regular_text(found["path"])
    except (OSError, UnicodeDecodeError):
        return None
    parts = text.split("\n## Return", 1)
    return parts[1].split("\n## ", 1)[0] if len(parts) == 2 else None


def verdict_file_reply(text: str, section: str, cwd=None) -> bool:
    """A review definition's verdict-file reply: its section has the `Verdict file:` rule (the review types), and
    among the non-blank lines line 2 is the count line, the verdict line follows when the rule returns one, then the
    path line (at most three words, the last ending in .md once quotes are stripped), then at most two lines (the
    closing lines, in any language); line 1 is not read. The path line must also name an existing file
    (verdict_file_exists). Such a reply has no result line to mark."""
    return verdict_reply_place(text, section, cwd) is not None


def verdict_reply_place(text: str, section: str, cwd=None):
    """The verdict file's path of a verdict-file reply (verdict_file_reply), or None for any other reply."""
    if VERDICT_RULE not in section:
        return None
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    middle = 2 if VERDICT_LINE_RULE in section else 1
    if len(lines) < 2 + middle or not COUNT_LINE.fullmatch(lines[1]):
        return None
    words = lines[1 + middle].split()
    if len(words) > 3 or not words[-1].strip("`'\"").endswith(".md"):
        return None
    if len(lines) - (2 + middle) > 2:
        return None
    return verdict_place(words[-1].strip("`'\""), cwd)


def verdict_file_exists(name: str, cwd) -> bool:
    """True when `name` has `-verdict` in its file name and is a regular file (os.stat, a link followed): as it is
    when absolute, else joined to the input `cwd` when that is a folder (a relative path without one never resolves;
    the harness passes an absolute `cwd`, and a relative `cwd` string would resolve from the hook process's folder).
    The file is never opened. Any error (a NUL in the path, a path too long, any other) is False, so the reply is
    judged as an ordinary one and an exception can never let it through."""
    return verdict_place(name, cwd) is not None


def verdict_place(name: str, cwd):
    """The path verdict_file_exists finds for `name`, or None."""
    try:
        place = Path(name)
        if "-verdict" not in place.name:
            return None
        if not place.is_absolute():
            if not (isinstance(cwd, str) and cwd and Path(cwd).is_dir()):
                return None
            place = Path(cwd) / place
        return place if stat.S_ISREG(os.stat(place).st_mode) else None
    except Exception:  # a hook that raises cannot block: closing here keeps the gate shut
        return None


def pointer_rule(found) -> bool:
    """True when the resolved definition's `## Return` section holds POINTER_RULE (the type name is not read)."""
    section = return_section(found)
    return section is not None and POINTER_RULE in section


def core_rule(found) -> bool:
    """True when the resolved definition's frontmatter (agent_def.frontmatter, as hook_agent reads its keys) sets CORE_KEY
    to CORE_VALUE. Its body is not read; a definition that cannot be read, or any other value, is False."""
    if not (isinstance(found, dict) and found.get("found") and isinstance(found.get("path"), str)):
        return False
    try:
        return load_sibling("agent_def").frontmatter(Path(found["path"])).get(CORE_KEY) == CORE_VALUE
    except Exception:  # an unreadable definition: no core limit, as definition() gives no answer
        return False


def return_file_paths(text: str) -> list:
    """The text after RETURN_FILE on every line that starts with it (lower case) once stripped; a bullet, other
    case or text before it is not such a line. Markdown is not read, so a line inside a fence counts too."""
    rows = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return [row.strip()[len(RETURN_FILE):] for row in rows if row.strip().startswith(RETURN_FILE)]


def return_file_ok(name: str, cwd) -> bool:
    """True when `name`, stripped of spaces, of one METHOD_MARKS or KO_METHOD_MARKS mark at its end, and then of
    backticks and quotes around it, is a non-empty regular file (os.stat, a link followed; the file is never opened):
    as it is when absolute, else joined to the input `cwd` when that is a folder (a relative path without one never
    resolves; a cwd that is itself relative is read from the hook process's folder). Any error (a NUL in the path, a
    file name too long, any other) is False, so an exception can never let it through."""
    try:
        text = name.strip()
        for mark in METHOD_MARKS + KO_METHOD_MARKS:  # a method mark after the path is not part of it
            if text.endswith(mark):
                text = text[:-len(mark)].rstrip()
                break
        place = Path(text.strip("`'\"").strip())
        if not place.is_absolute():
            if not (isinstance(cwd, str) and cwd and Path(cwd).is_dir()):
                return False
            place = Path(cwd) / place
        found = os.stat(place)
        return stat.S_ISREG(found.st_mode) and found.st_size > 0
    except Exception:  # a hook that raises cannot block: closing here keeps the gate shut
        return False


def needs_mark(text: str, found, cwd=None, verdict_files=True) -> bool:
    """True when the definition asks for marks (`(unverified)` in its `## Return` section) and the reply holds none
    (see the docstring's mark check). `cwd` is the input cwd a relative verdict path resolves from; without
    `verdict_files` (a reply over a length limit) the verdict-file exemption is not tried and no path is stat'ed."""
    section = return_section(found)
    if (section is None or "(unverified)" not in section
            or (verdict_files and verdict_file_reply(text, section, cwd))):
        return False
    return not any(mark in text for mark in METHOD_MARKS + KO_METHOD_MARKS)


# --- input ---------------------------------------------------------------------------------------------
def git_out(cwd: Path, *args: str) -> str:
    try:
        proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def layer_files(cwd) -> list:
    """The user layer file, then the project layer file of `cwd` (none outside git)."""
    files = [rules_layer.user_file()[0]]
    if isinstance(cwd, str) and cwd and Path(cwd).is_dir():
        top = git_out(Path(cwd), "rev-parse", "--show-toplevel")
        if top:
            git_dir = git_out(Path(cwd), "rev-parse", "--path-format=absolute", "--git-dir")
            common = git_out(Path(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir")
            linked = bool(git_dir and common and Path(git_dir) != Path(common))
            files.append(rules_layer.project_file(Path(top), Path(common).parent if linked else None)[0])
    return files


def limit_for(cwd) -> tuple:
    """(`return_lines`, `return_chars`) from the user layer, then the project layer of `cwd` (none outside git)."""
    values, warns = rules_layer.limits(layer_files(cwd))
    for warn in warns:
        print(f"hook_return: {warn}", file=sys.stderr)
    return values["return_lines"], values["return_chars"]


def peer_limit_for(cwd) -> tuple:
    """(lines, characters) for a peer handoff turn: `peer_return_lines` and `peer_return_chars` (rules_layer.peer_limits,
    same layers as limit_for), or `return_lines` and `return_chars` when those are smaller."""
    files = layer_files(cwd)
    values, warns = rules_layer.limits(files)
    peer, more = rules_layer.peer_limits(files)
    for warn in warns + more:
        print(f"hook_return: {warn}", file=sys.stderr)
    return (min(peer["peer_return_lines"], values["return_lines"]),
            min(peer["peer_return_chars"], values["return_chars"]))


def text_or_none(value):
    return value if isinstance(value, str) else None


def utf8_size(text: str) -> int:
    """Bytes of `text` in UTF-8, for the event record only (the gate judges lines). A lone surrogate (JSON
    `\\ud800`) counts as its 3 bytes instead of raising before the length check."""
    return len(text.encode("utf-8", "surrogatepass"))


# --- saved replies -------------------------------------------------------------------------------------
def real_folder(place: Path) -> None:
    """Makes `place` (0o700) when missing; raises OSError when it is there and not a folder (a link included)."""
    try:
        found = os.lstat(place)
    except FileNotFoundError:
        try:
            os.mkdir(place, 0o700)
            return
        except FileExistsError:
            found = os.lstat(place)
    if not stat.S_ISDIR(found.st_mode):
        raise OSError(f"{place} is not a folder")


def prune(base: Path, now: float) -> None:
    """Removes at most PRUNE_MAX saved replies older than KEEP_SECONDS (see the docstring); failures are ignored.
    Deliberate shortcut: every save scans the whole returns folder; keep an index if it ever holds tens of thousands
    of files."""
    removed = 0
    try:
        sessions = [e for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return
    for session in sessions:
        try:
            entries = list(os.scandir(session.path))
        except OSError:
            continue
        for entry in entries:
            try:
                if not (entry.is_file(follow_symlinks=False) and SAVED_NAME.fullmatch(entry.name)
                        and now - entry.stat(follow_symlinks=False).st_mtime > KEEP_SECONDS):
                    continue
                os.unlink(entry.path)
            except OSError:
                continue
            removed += 1
            if removed >= PRUNE_MAX:
                return


def returns_base(root) -> Path:
    return (Path(root) if root is not None else devenv_state.default_root()) / RETURNS


def free(place: Path) -> bool:
    """True when nothing (not even a broken link) is at `place`; raises OSError for other errors."""
    try:
        os.lstat(place)
    except FileNotFoundError:
        return True
    return False


def sent_back_place(base: Path, session: str, agent: str) -> Path:
    return base / session / f"{agent}{SENT_BACK}"


def take_sent_back(base: Path, session: str, agent: str) -> bool:
    """Removes this agent's send-back record and returns True when it was there (anything but a folder: a link or a
    FIFO is removed without being followed or opened). Only when `base` and its session folder are real folders
    (lstat), so nothing is removed through a link. A folder at the record's place stays (one stderr line)."""
    try:
        if not (stat.S_ISDIR(os.lstat(base).st_mode) and stat.S_ISDIR(os.lstat(base / session).st_mode)):
            return False
    except OSError:
        return False
    try:
        os.unlink(sent_back_place(base, session, agent))
    except FileNotFoundError:
        return False
    except OSError as exc:  # a folder (EISDIR or EPERM) or any other failure: the plain name
        print(f"hook_return: send-back record not removed ({type(exc).__name__}: {exc})", file=sys.stderr)
        return False
    return True


def mark_sent_back(payload, root) -> None:
    """Writes the empty send-back record `<state folder>/returns/<session_id>/<agent_id>.sent-back` (0o600) right
    before a send-back for length, so that agent's next save is named as a rewrite. Something already there that is not a
    folder (an earlier record, a link, a FIFO) is left as it is and never opened; a folder there, or a failed
    write, gives one stderr line. The send-back goes out either way; it never raises OSError."""
    session, agent = payload.get("session_id"), payload.get("agent_id")
    if not all(isinstance(v, str) and SAFE_ID.fullmatch(v) for v in (session, agent)):
        return  # save_reply has printed its line
    base = returns_base(root)
    place = sent_back_place(base, session, agent)
    try:
        base.parent.mkdir(parents=True, exist_ok=True)
        real_folder(base)
        real_folder(base / session)
        try:
            found = os.lstat(place)
        except FileNotFoundError:
            try:
                os.close(devenv_state.regular_fd(str(place), os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600))
            except FileExistsError:  # made between the lstat and the open: it is a record already
                pass
            return
        if stat.S_ISDIR(found.st_mode):
            print(f"hook_return: send-back record not written ({place} is a folder)", file=sys.stderr)
    except OSError as exc:
        print(f"hook_return: send-back record not written ({type(exc).__name__}: {exc})", file=sys.stderr)


def masked_reply(text: str) -> tuple:
    """(the masked text, the number of lines it changed, the masking function), or (None, 0, None) when masking fails
    (see the docstring). The masking module is loaded here, not at the top, so a broken one fails this way too. Lines
    are counted, not the values' kinds (check_handoff.secret_parts skips a line holding EXAMPLE; the masking does
    not)."""
    try:
        redact = load_sibling("check_handoff").redact
        masked = redact(text, narrow_keys=True)
        changed = sum(1 for was, now in zip(text.split("\n"), masked.split("\n")) if was != now)
    except Exception as exc:  # loading included: the text is then written nowhere
        print(f"hook_return: masking failed ({type(exc).__name__}); the reply is not saved and its head is not "
              "recorded", file=sys.stderr)
        return None, 0, None
    if changed:
        print(f"hook_return: {changed} line(s) of the reply masked as secret-like before it is saved and recorded",
              file=sys.stderr)
    return masked, changed, lambda head: redact(head, narrow_keys=True)


def save_reply(payload, text, root, size: int):
    """Writes the reply to a new `<state folder>/returns/<session_id>/<agent_id>-<n>.md` (or `-<n>-rewrite.md` when
    this call took a send-back record) and returns its path, or prints one stderr line and returns None (see the
    docstring); it never raises OSError. `size` is the reply's byte count as it came: SAVE_MAX is judged on it, never
    on the masked `text`. `text` None (masking failed, masked_reply printed the line) saves nothing after the
    send-back record is taken."""
    session, agent = payload.get("session_id"), payload.get("agent_id")
    if not all(isinstance(v, str) and SAFE_ID.fullmatch(v) for v in (session, agent)):
        print("hook_return: reply not saved (no usable session_id or agent_id)", file=sys.stderr)
        return None
    base = returns_base(root)
    ending = f"{REWRITE}.md" if take_sent_back(base, session, agent) else ".md"  # before the size check: see docstring
    if text is None:
        return None
    if size > SAVE_MAX:
        print(f"hook_return: reply not saved ({size} bytes, over {SAVE_MAX})", file=sys.stderr)
        return None
    data = text.encode("utf-8", "surrogatepass")
    try:
        base.parent.mkdir(parents=True, exist_ok=True)
        real_folder(base)
        prune(base, time.time())
        real_folder(base / session)
        n = 1
        while True:
            target = base / session / f"{agent}-{n}{ending}"
            if not (free(base / session / f"{agent}-{n}.md") and free(base / session / f"{agent}-{n}{REWRITE}.md")):
                n += 1
                continue
            try:
                fd = devenv_state.regular_fd(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600)
            except FileExistsError:
                n += 1
                continue
            try:
                written = 0
                while written < len(data):
                    written += os.write(fd, data[written:])
            finally:
                os.close(fd)
            return target
    except OSError as exc:
        print(f"hook_return: reply not saved ({type(exc).__name__}: {exc})", file=sys.stderr)
        return None


# --- decisions -----------------------------------------------------------------------------------------
def taken(payload, text, saved, root, masked, mask) -> None:
    """A reply this gate takes: one return record in the lane ledger of the input `cwd`'s project
    (lane_ledger.record_return: the head of `text`, the masked text, masked once more by `mask` after the head's
    clean-up, the saved path or none, the lines masked, and the mask-failed note with a fixed head when `text` is
    None), so the main session's stop can show it once. Nothing is written without a UUID session id, a usable agent
    id or a `cwd` folder; a record that cannot be written gives one stderr line and the reply is taken as it would
    be."""
    try:
        ledger = load_sibling("lane_ledger")
        ledger.record_return(root if root is not None else devenv_state.default_root(), payload, text, saved,
                             masked=masked, save_note=ledger.MASK_FAILED if text is None else None, mask=mask)
    except Exception as exc:  # the record is extra: the gate's decision and output stay as they are
        print(f"hook_return: return record not written ({type(exc).__name__}: {exc})", file=sys.stderr)


def record(kind, lean_on, root, **counters):
    problem = events.record(kind, lean_on=lean_on, root=root, **counters)
    if problem:
        print(f"hook_return: event not recorded: {problem}", file=sys.stderr)


def lean_gate(payload, root):
    """(lean_on, warning) where warning is the notice JSON when the lean state is unknown, else None. An unknown
    state is judged as on (breaking the state file must not lift the length check)."""
    session_id = payload.get("session_id") if isinstance(payload.get("session_id"), str) else None
    status = devenv_state.lean_status(payload.get("cwd"), session_id, root=root, strict=True)
    if status["scope"] == "unknown":
        return True, {"systemMessage": f"devenv: lean state unreadable ({status['error']}); "
                                       "the return length gate judged this reply as if lean mode were on"}
    return bool(status["on"]), None


def with_warning(out, warning):
    """`out` (None to pass) with the unknown-state notice added; the notice alone when `out` is None."""
    if warning is None:
        return out
    return dict(out or {}, **warning)


def hits_for(text: str, payload, core=False) -> tuple:
    """(hits, limits, resolved definition, pointer, clean): hits names what is over the limits or missing (reason_text);
    pointer is True for a reply with a `return file:` line from a type with the pointer rule, whose limits are then
    POINTER_LINES and POINTER_CHARS or the smaller layer limits. Its path is checked only without a length hit. With
    `core` (the stop point, a saved reply) a reply that is no pointer, from a type with the core rule, has the character limit
    CORE_CHARS or the smaller layer limit. clean is True when nothing but that core limit is hit."""
    limits = limit_for(payload.get("cwd"))
    found = resolved(payload)
    paths = return_file_paths(text) if pointer_rule(found) else []
    if paths:
        limits = (min(POINTER_LINES, limits[0]), min(POINTER_CHARS, limits[1]))
    lines, chars = count_lines(text), count_chars(text)
    hits = {}
    if lines > limits[0]:
        hits["lines"] = lines
    if chars > limits[1]:
        hits["chars"] = chars
    long = bool(hits)  # over the layer or pointer limits; the core limit alone does not count
    if core and not paths and core_rule(found):
        limits = (limits[0], min(CORE_CHARS, limits[1]))
        if chars > limits[1]:
            hits["chars"] = chars
    if paths and not long:  # a long reply goes back anyway: no path is stat'ed, so a stat that hangs cannot pass it
        if len(paths) > 1:
            hits["pointer"] = "many"
        elif not return_file_ok(paths[0], payload.get("cwd")):
            hits["pointer"] = "path"
    if needs_mark(text, found, payload.get("cwd"), verdict_files=not long):  # a long reply goes back anyway
        hits["method"] = True
    return hits, limits, found, bool(paths), not long and not set(hits) - {"chars"}


# --- peer handoff turn ---------------------------------------------------------------------------------
def agent_files(payload):
    """(transcript, meta file) of this agent, found as agent_def.meta_type finds the meta file: the input's
    agent_transcript_path, else subagents/agent-<agent_id>.jsonl in the folder of transcript_path without .jsonl; None
    when neither rule applies or agent_def cannot be loaded."""
    try:
        ad = load_sibling("agent_def")
    except Exception:  # an unloadable agent_def: no teammate is known, as meta_type gives
        return None
    own, main, agent = payload.get("agent_transcript_path"), payload.get("transcript_path"), payload.get("agent_id")
    if isinstance(own, str) and own.endswith(".jsonl"):
        return Path(own), Path(own[:-len(".jsonl")] + ".meta.json")
    if isinstance(main, str) and main.endswith(".jsonl") and isinstance(agent, str) and ad.META_ID.fullmatch(agent):
        folder = Path(main[:-len(".jsonl")]) / "subagents"
        return folder / f"agent-{agent}.jsonl", folder / f"agent-{agent}.meta.json"
    return None


def teammate(meta: Path) -> bool:
    """True when the meta file's `taskKind` is TEAMMATE. A file that is not regular, is over agent_def.META_MAX bytes,
    cannot be read or is not JSON gives False without being opened or waited on (as agent_def.meta_type)."""
    try:
        if os.stat(meta).st_size > load_sibling("agent_def").META_MAX:
            return False
        found = json.loads(devenv_state.regular_text(meta))  # a FIFO raises OSError instead of blocking
    except Exception:  # unreadable, not JSON, an unloadable agent_def: not known to be a teammate
        return False
    return isinstance(found, dict) and found.get("taskKind") == TEAMMATE


def recipient(to):
    """A SendMessage `to` without a trailing ` [ref]` and surrounding spaces (the rule of hook_agent's rule 7, read
    once from the right so a long run of spaces costs linear time), or None."""
    if not isinstance(to, str):
        return None
    name = to.strip()
    if name.endswith("]"):
        left = name.rfind("[")
        if left > 0 and name[left - 1].isspace() and "]" not in name[left + 1:-1]:
            name = name[:left].rstrip()
    return name or None


def tail_records(path) -> list:
    """The records of the transcript's last PEER_TAIL bytes: one JSON value per line (lines split on `\\n` only), BAD
    for a line that is not UTF-8 or not JSON, a blank line included; only the empty piece after the final newline is
    left out, and the first line is dropped when the read starts inside the file (it may be cut). Raises OSError (a
    FIFO, a folder or another file that is not regular included)."""
    with devenv_state.regular_open(str(path)) as fh:
        size = os.fstat(fh.fileno()).st_size
        start = max(0, size - PEER_TAIL)
        fh.seek(start)
        rows = fh.read(size - start).split(b"\n")
    if start:
        rows = rows[1:]
    if rows and rows[-1] == b"":
        rows = rows[:-1]
    out = []
    for raw in rows:
        try:
            out.append(json.loads(raw.decode("utf-8")))
        except (UnicodeDecodeError, ValueError, RecursionError):
            out.append(BAD)
    return out


def content_of(record):
    message = record.get("message")
    return message.get("content") if isinstance(message, dict) else None


def record_kind(record) -> str:
    """`boundary` (a `user` record whose content is text, or a list holding a block that is not a tool result),
    `end` (an `assistant` record whose stop_reason is end_turn), `odd` (BAD, a value that is not an object, or a
    `user` record of another shape) or `other` (tool results only, attachment, api-request-blob and the rest)."""
    if not isinstance(record, dict):
        return "odd"
    if record.get("type") == "user":
        content = content_of(record)
        if isinstance(content, str):
            return "boundary"
        if isinstance(content, list) and content and all(isinstance(b, dict) for b in content):
            return "other" if all(b.get("type") == "tool_result" for b in content) else "boundary"
        return "odd"
    message = record.get("message")
    if record.get("type") == "assistant" and isinstance(message, dict) and message.get("stop_reason") == "end_turn":
        return "end"
    return "other"


def message_calls(record) -> list:
    """(tool_use id, recipient) of each SendMessage tool_use block of an `assistant` record; the recipient is None
    when the input or its `to` gives none (recipient)."""
    content = content_of(record) if isinstance(record, dict) and record.get("type") == "assistant" else None
    if not isinstance(content, list):
        return []
    return [(b.get("id"), recipient(b["input"].get("to")) if isinstance(b.get("input"), dict) else None)
            for b in content if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "SendMessage"]


def delivered(turn, calls) -> bool:
    """True when every call (message_calls) has a tool result in `turn`, matched by its tool_use id, and none of them
    failed: `is_error` true, or the record's toolUseResult with `success` false."""
    results = {}
    for record in turn:
        content = content_of(record) if record.get("type") == "user" else None
        if not isinstance(content, list):
            continue
        outcome = record.get("toolUseResult")
        failed = isinstance(outcome, dict) and outcome.get("success") is False
        for block in content:
            if block.get("type") == "tool_result":
                ok = block.get("is_error") is not True and not failed
                results[block.get("tool_use_id")] = results.get(block.get("tool_use_id"), True) and ok
    return all(isinstance(tid, str) and results.get(tid) is True for tid, _ in calls)


def tag_senders(record):
    """The `teammate_id` of every `teammate-message` tag of a boundary record, or None when who wrote it is not known:
    a text holds other than whitespace outside its tags, its opening and closing tags differ in number, a tag has no
    `teammate_id` attribute or more than one (attribute names read whole: `data-teammate_id` is another name), or a
    list holds a block that is neither text nor a tool result (tool results are not read)."""
    content = content_of(record)
    if isinstance(content, str):
        texts = [content]
    else:
        texts = []
        for block in content:
            if block.get("type") == "tool_result":
                continue
            if block.get("type") != "text" or not isinstance(block.get("text"), str):
                return None
            texts.append(block["text"])
    ids = []
    for text in texts:
        opening = open_tags(text)
        if opening is None or len(opening) != text.count(TAG_CLOSE):
            return None
        outside, pos = [], 0
        for start, end in opening:
            if start < pos:  # inside the tag before (nested): its id is still read below
                continue
            close = text.find(TAG_CLOSE, end)
            if close < 0:
                return None
            outside.append(text[pos:start])
            pos = close + len(TAG_CLOSE)
        outside.append(text[pos:])
        if "".join(outside).strip():
            return None
        for start, end in opening:
            found = [value for name, value in TAG_ATTRIBUTE.findall(text[start + len(TAG_NAME):end - 1])
                     if name == "teammate_id"]
            if len(found) != 1:  # none, or two that may disagree
                return None
            ids.append(found[0])
    return ids


def open_tags(text: str):
    """(start, end) of every opening `teammate-message` tag (from `<teammate-message` to the next `>`), found in one
    scan so that a text with many opening parts takes linear time; None when an opening part meets another one, or the
    end of the text, before its `>`."""
    found, start = [], None
    for token in TAG_TOKEN.finditer(text):
        if token.group() != ">":
            if start is not None:
                return None
            start = token.start()
        elif start is not None:
            found.append((start, token.end()))
            start = None
    return None if start is not None else found


def end_text(record):
    """The text blocks of an end record joined by newlines; "" for one without text (a thinking record); None when a
    text block holds no string."""
    content = content_of(record)
    if not isinstance(content, list):
        return None
    texts = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return None if any(not isinstance(t, str) for t in texts) else "\n".join(texts)


def folded(text: str) -> str:
    return " ".join(text.split())


def peer_turn(payload, text) -> bool:
    """True only when this stop ends a peer handoff turn (see the docstring); any doubt is False. A teammate whose
    transcript cannot be found or read gives one stderr line of fixed words."""
    if return_file_paths(text):  # a pointer keeps the pointer and mark checks
        return False
    files = agent_files(payload)
    if files is None or not teammate(files[1]):
        return False
    try:
        records = tail_records(files[0])
    except FileNotFoundError:
        print("hook_return: peer turn not judged (transcript missing); the usual limits apply", file=sys.stderr)
        return False
    except OSError:
        print("hook_return: peer turn not judged (transcript unreadable); the usual limits apply", file=sys.stderr)
        return False
    start, passed = None, False
    for at in range(len(records) - 1, -1, -1):
        kind = record_kind(records[at])
        if kind == "odd":  # inside this turn: a record nobody can say who wrote
            return False
        if kind == "boundary":
            passed = True
        elif kind == "end" and passed:
            start = at + 1
            break
    if start is None:  # the turn before is not in the read part
        return False
    turn = records[start:]
    bounds = [at for at, record in enumerate(turn) if record_kind(record) == "boundary"]
    known = {name for record in records for _, name in message_calls(record) if name} - set(MAIN_NAMES)
    if not bounds:
        return False
    calls = [found for record in turn for found in message_calls(record)]
    if any(name is None or name in MAIN_NAMES for _, name in calls):  # nowhere known, or its end may report to main
        return False
    if not delivered(turn, calls):  # a handoff that failed or has no result
        return False
    for at in bounds:
        ids = tag_senders(turn[at])
        if not ids or any(sender not in known for sender in ids):
            return False
    after = turn[bounds[-1] + 1:]
    if not any(name in known for record in after for _, name in message_calls(record)):
        return False
    for record in after:
        if record_kind(record) == "end":
            said = end_text(record)
            if said is None or (said and folded(said) != folded(text)):
                return False
    return True


def peer_reason_text(hits: dict, limits: tuple, saved) -> str:
    """The rewrite request for a peer handoff turn over its limits (fixed words, the counts and the saved path)."""
    line_limit, char_limit = limits
    parts = []
    if "lines" in hits:
        parts.append(f"{hits['lines']}-line return; the limit for this turn is {line_limit} lines.")
    if "chars" in hits:
        parts.append(f"{hits['chars']}-character return; the limit for this turn is {char_limit} characters.")
    parts.append(f"{PEER_TURN} to another teammate, so its last message is limited to {line_limit} lines and "
                 f"{char_limit} characters: write only whom you handed what. The first-line and closing-line rules "
                 "of your agent definition do not apply to this turn. Send anything the main session must decide or "
                 "know to the main session with SendMessage.")
    if saved is not None:
        parts.append(f"The full text is saved in the file {saved}; put the line `full text: {saved}` in the rewrite "
                     "(it counts toward the limit).")
    return coded([f"peer-{name}" for name in hits], f"{HOOK_MARK} {' '.join(parts)} Then finish again.")


def found_by_meta(payload) -> bool:
    """True when the input (with an empty agent_type) resolves to an installed definition through the
    `customAgentType` of its meta file (resolved, meta_type)."""
    found = resolved(payload)
    return isinstance(found, dict) and bool(found.get("found"))


def evidence_reason(text: str, found, cwd) -> str | None:
    """The evidence send-back for a verdict-file reply (needs_mark's exemption: the definition's `## Return` section
    has `(unverified)` and VERDICT_RULE, and verdict_reply_place finds the file), else None. The verdict file, read
    as a regular file of at most SAVE_MAX bytes, must say H 1 or more on line 2 (review_rounds.verdict_counts) and not
    be a structure verdict (review_rounds.key_of); then it goes back when the lines in the definitions' shape
    (review_rounds.evidence_lines, the one reader of that shape; `review record` reads no finding line) are not as
    many as that H, or one of them holds no
    evidence field. Anything that cannot be read or loaded is None: such a verdict is left to the record. The reason
    gives line numbers and counts, never the verdict's words."""
    section = return_section(found)
    if section is None or "(unverified)" not in section:
        return None
    place = verdict_reply_place(text, section, cwd)
    if place is None:
        return None
    try:
        rr = load_sibling("review_rounds")
        if rr.key_of(place).endswith(rr.STRUCTURE_ENDING):
            return None
        with devenv_state.regular_open(str(place)) as fh:
            data = fh.read(SAVE_MAX + 1)
        if len(data) > SAVE_MAX:
            return None
        _, h, _, _ = rr.verdict_counts(data, place)
        lines, bare = rr.evidence_lines(data.decode("utf-8"))
        shown = rr.shown_lines(bare)
    except Exception:  # unreadable, no count line or a module that cannot load: left to the record as before
        return None
    if h == 0 or (len(lines) == h and not bare):
        return None
    parts = []
    if len(lines) != h:
        parts.append(f"Its line 2 says H {h} but {len(lines)} line{'' if len(lines) == 1 else 's'} of the verdict file "
                     f"{'holds' if len(lines) == 1 else 'hold'} an H finding in the shape `{{H, …}}`.")
    if bare:
        parts.append(f"The H finding line{'' if len(bare) == 1 else 's'} at {shown} of the verdict file "
                     f"{'holds' if len(bare) == 1 else 'hold'} no evidence field.")
    return coded(["evidence"],
            f"{HOOK_MARK} {' '.join(parts)} Write each H finding as one line `{{H, claim, <field>, location}}` (only a "
            f"`- ` and a round tag such as `[H new]` may stand before the `{{`, the closing `}}` ends the line but for "
            f"one mark such as `(read)`, and the finding is not wrapped onto the next line), with its field in that "
            f"line: "
            f"`regress:` (behavior the order did not ask to change differs from the parent commit), `class:` (data "
            f"loss, secret, gate opens wrongly or stall) together with `origin: <path:line>`, or `quote:` (two quoted "
            f"lines that contradict each other). Add the field, or lower the finding to M and fix line 2's counts, "
            f"write the verdict file again, then finish again with a reply of the same shape, its count line the "
            f"same as line 2 of the fixed verdict file. `review record` writes line 2 as it is, so an H left without "
            f"a field counts as H.")


def decide_stop(payload, root):
    text = text_or_none(payload.get("last_assistant_message"))
    if text is None:
        return None  # auto mode: the report went through SubagentHandback
    size, chars = utf8_size(text), count_chars(text)
    lean_on, warning = lean_gate(payload, root)
    shown, masked, mask = masked_reply(text)  # saved and recorded masked; the judging below reads `text` as it came
    saved = save_reply(payload, shown, root, size)  # every reply, lean mode on, off or unreadable; judging needs it on
    shown_on, flags = (None, {"lean_unknown": 1}) if warning else (lean_on, {})  # an unknown state is judged as on
    agent_type = payload.get("agent_type")
    typed = isinstance(agent_type, str) and bool(agent_type.strip())
    retry = payload.get("stop_hook_active") is True
    known = lean_on and (typed or found_by_meta(payload))
    if retry or not known:
        if known:  # let through unread after a send-back: still counted, as a `retry` pass
            payload["devenv_judged"] = payload["devenv_retry"] = True
        record("return_pass", shown_on, root, bytes=size, chars=chars, **flags)
        taken(payload, shown, saved, root, masked, mask)
        return with_warning(None, warning)
    payload["devenv_judged"] = True
    if warning is None and peer_turn(payload, text):  # an unreadable lean state keeps the usual judgement
        limits = peer_limit_for(payload.get("cwd"))
        lines = count_lines(text)
        hits = {name: n for name, n, cap in (("lines", lines, limits[0]), ("chars", chars, limits[1])) if n > cap}
        if not hits:
            record("return_pass", shown_on, root, bytes=size, chars=chars, **flags)
            taken(payload, shown, saved, root, masked, mask)
            return None
        record("return_block", shown_on, root, lines=lines, bytes=size, chars=chars, no_method=0, **flags)
        mark_sent_back(payload, root)
        return {"decision": "block", "reason": peer_reason_text(hits, limits, saved)}
    hits, limits, found, pointer, clean = hits_for(text, payload, core=saved is not None)  # unsaved: the layer limits
    evidence = evidence_reason(text, found, payload.get("cwd")) if clean else None
    if evidence is not None and not hits:
        record("return_block", shown_on, root, lines=count_lines(text), bytes=size, chars=chars, no_evidence=1, **flags)
        return with_warning({"decision": "block", "reason": evidence}, warning)
    if not hits:
        record("return_pass", shown_on, root, bytes=size, chars=chars, **flags)
        taken(payload, shown, saved, root, masked, mask)
        return with_warning(None, warning)
    if evidence is not None:
        flags["no_evidence"] = 1
    record("return_block", shown_on, root, lines=count_lines(text), bytes=size, chars=chars,
           no_method=int("method" in hits), **flags)
    if "lines" in hits or "chars" in hits:
        mark_sent_back(payload, root)
    ending = "Then finish again." if evidence is None else evidence.removeprefix(HOOK_MARK).strip()
    reason = reason_text(hits, limits, ending, can_write(payload, found), saved, pointer)
    if evidence is not None:  # over the core limit alone: one request, the length first, then the evidence
        codes = reason.codes + evidence.codes
        reason = coded(codes, reason)
    return with_warning({"decision": "block", "reason": reason}, warning)


def mark_once(data, agent_id, session_id=None) -> bool:
    """True when this call wrote the marker (deny now); False when the gate's own marker for this session and agent
    is there, or the marker cannot be written. The marker holds {"session_id", "agent_id"}: one already there with
    other content (planted, another session's, or an older empty one) is written over and the call denied, so only
    a denial this gate made lets the retry through."""
    if not (isinstance(agent_id, str) and SAFE_ID.fullmatch(agent_id)):
        print("hook_return: no usable agent_id; not denying", file=sys.stderr)
        return False
    if not data or not Path(data).is_absolute():
        print(f"hook_return: --data is not an absolute path ({data!r}); not denying", file=sys.stderr)
        return False
    folder = Path(data) / "handback"
    marker = str(folder / agent_id)
    mine = json.dumps({"session_id": session_id if isinstance(session_id, str) else None, "agent_id": agent_id},
                      sort_keys=True)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            place = os.lstat(marker).st_mode
        except FileNotFoundError:
            place = None
        if place is not None and stat.S_ISDIR(place):  # it may hold data: left alone, and no retry is ever blocked
            print(f"hook_return: the marker {marker} is a folder; not denying", file=sys.stderr)
            return False
        if place is not None and not stat.S_ISREG(place):  # a FIFO, socket, device or link: never opened
            os.unlink(marker)
            place = None
        if place is None:
            fd = devenv_state.regular_fd(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o666)
        else:
            try:
                with os.fdopen(devenv_state.regular_fd(marker, os.O_RDONLY | NOFOLLOW), "rb") as fh:
                    found = fh.read(4096)
                try:
                    same = json.dumps(json.loads(found.decode("utf-8")), sort_keys=True) == mine
                except (UnicodeDecodeError, ValueError, TypeError):
                    same = False
                if same:
                    return False
                fd = devenv_state.regular_fd(marker, os.O_WRONLY | os.O_TRUNC | NOFOLLOW)
            except OSError as exc:
                print(f"hook_return: cannot check the marker ({exc}); not denying", file=sys.stderr)
                return False
    except OSError as exc:
        print(f"hook_return: cannot write the marker ({exc}); not denying", file=sys.stderr)
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(mine)
    return True


def denied_before(data, agent_id, session_id=None) -> bool:
    """True when the marker of a denial (mark_once) of this session and agent is there. It only reads, for the usage
    line of a report already let through; a marker that cannot be read, or that is not this gate's own, is False."""
    try:
        if not (SAFE_ID.fullmatch(agent_id) and Path(data).is_absolute()):
            return False
        marker = str(Path(data) / "handback" / agent_id)
        with os.fdopen(devenv_state.regular_fd(marker, os.O_RDONLY | NOFOLLOW), "rb") as fh:
            found = json.loads(fh.read(4096).decode("utf-8"))
        return found == {"session_id": session_id if isinstance(session_id, str) else None, "agent_id": agent_id}
    except Exception:  # the record is extra: the report is taken either way
        return False


def decide_handback(payload, root, data):
    if payload.get("tool_name") != HANDBACK_TOOL:
        return None
    tool_input = payload.get("tool_input")
    text = text_or_none(tool_input.get("message")) if isinstance(tool_input, dict) else None
    if text is None:
        return None
    size, chars = utf8_size(text), count_chars(text)
    lean_on, warning = lean_gate(payload, root)
    shown, masked, mask = masked_reply(text)  # saved and recorded masked; the judging below reads `text` as it came
    saved = save_reply(payload, shown, root, size)  # every reply, lean mode on, off or unreadable; judging needs it on
    shown_on, flags = (None, {"lean_unknown": 1}) if warning else (lean_on, {})  # an unknown state is judged as on
    if not lean_on:
        record("return_pass", shown_on, root, bytes=size, chars=chars, **flags)
        taken(payload, shown, saved, root, masked, mask)
        return None
    payload["devenv_judged"] = True
    hits, limits, found, pointer, _ = hits_for(text, payload)
    if not hits or not mark_once(data, payload.get("agent_id"), payload.get("session_id")):
        payload["devenv_retry"] = denied_before(data, payload.get("agent_id"), payload.get("session_id"))
        record("return_pass", shown_on, root, bytes=size, chars=chars, **flags)
        taken(payload, shown, saved, root, masked, mask)
        return with_warning(None, warning)
    record("handback_deny", shown_on, root, lines=count_lines(text), bytes=size, chars=chars,
           no_method=int("method" in hits), **flags)
    if "lines" in hits or "chars" in hits:
        mark_sent_back(payload, root)
    return with_warning({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason_text(hits, limits, f"Then call {HANDBACK_TOOL} again.",
                                                can_write(payload, found), saved, pointer),
    }}, warning)


# --- CLI -----------------------------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which blocks on these events
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        sys.exit(EXIT_ERROR)


def note(data, out, root):
    """The usage line of a reply this gate judged (usage_log.verdict)."""
    try:
        sys.stdout.flush()  # the answer leaves first: a record module that ends the process loses no refusal
        load_sibling("usage_log").verdict("hook_return.py", data, out, root=root)
    except BaseException:  # a broken record module, even one that exits, never changes the answer
        pass


def main(argv=None) -> int:
    parser = Parser(prog="hook_return.py", description="devenv return length gate")
    sub = parser.add_subparsers(dest="point", required=True, parser_class=Parser)
    stop = sub.add_parser("stop", help="SubagentStop")
    stop.add_argument("--root", default=None, help="state folder for tests and replay only")
    handback = sub.add_parser("handback", help=f"PreToolUse on {HANDBACK_TOOL}")
    handback.add_argument("--data", required=True, help="plugin data folder (holds the once-only markers)")
    handback.add_argument("--root", default=None, help="state folder for tests and replay only")
    args = parser.parse_args(argv)

    raw = sys.stdin.buffer.read()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        print(f"hook_return: input is not JSON ({exc}); passing", file=sys.stderr)
        return 0
    if not isinstance(payload, dict):
        print("hook_return: input is not a JSON object; passing", file=sys.stderr)
        return 0
    if args.point == "stop":
        out = decide_stop(payload, args.root)
    else:
        out = decide_handback(payload, args.root, args.data)
    if out is not None:
        # ASCII escapes: a character the stdout encoding cannot write (a lone surrogate from a file name, a narrow locale) must not end the hook and drop the decision
        sys.stdout.write(json.dumps(out) + "\n")
    note(payload, out, args.root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
