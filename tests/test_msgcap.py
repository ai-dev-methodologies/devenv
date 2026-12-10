"""Tests for the peer handoff turn of the return gate (unit msgcap-u1).

At SubagentStop, while lean mode is on, a teammate's turn whose every received message came from a known peer and that
handed the round to a known peer after the last of them gets the small limits `peer_return_lines` (5) and
`peer_return_chars` (300) and no mark or pointer check. Every other turn, and every turn the gate cannot be sure of,
is judged as before.

- C1  the decision table (written out row by row) and its fixed rows.
- C1b the sender table and the monotonic test, both generated here, never listed by hand.
- C2  the cases the gate cannot judge, and the transcripts it can judge although something in them is odd.
- C3  every row that is not a peer handoff turn gives the same decision as the parent hook_return.py (0677f46).
- C4  the two limit keys in rules_layer.

Every transcript is made up in the shape of a real teammate transcript (tool results as user records, attachment and
api-request-blob records, a reminder record); no real transcript text is used. Every run uses a temporary HOME and a
temporary state folder, and calls the stop point inside this process.
"""
import contextlib
import copy
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
PARENT = "0677f46"
SESSION = "fixture-session"
AGENT = "a0123456789abcdef"
PEER, STRANGER, LANE, WORKER = "peer-rev", "stranger-lane", "peer-impl", "worker-def"
LEAD = "team-lead"
TAIL = 2 * 1024 * 1024
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
PEER_WORDS = "This turn handed the round to another teammate"
WORKER_RETURN = ("- End each result line with how you know it: (ran), (reran), (read), (inferred) or (unverified).\n"
                 "- When the order names a return file, end with a pointer of at most 8 lines and 1,200 characters.")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HOOK = load(SCRIPTS / "hook_return.py", "hook_return_under_test_msgcap")
RL = load(SCRIPTS / "rules_layer.py", "rules_layer_under_test_msgcap")
DS = load(SCRIPTS / "devenv_state.py", "devenv_state_under_test_msgcap")

# --- made-up transcript records ---------------------------------------------------------------------------------------
_ids = itertools.count(1)


def rec(kind, **fields):
    n = next(_ids)
    base = {"parentUuid": f"u-{n - 1}", "isSidechain": True, "type": kind, "uuid": f"u-{n}",
            "timestamp": "2026-01-01T00:00:00.000Z", "sessionId": SESSION, "agentId": AGENT}
    base.update(fields)
    return base


def tag(sender, body="Round 2 is ready: the notes are in the round file."):
    return f'<teammate-message teammate_id="{sender}" summary="round note">\n{body}\n</teammate-message>'


def said(content, **extra):
    return rec("user", message={"role": "user", "content": content}, userType="external", **extra)


def received(*senders):
    return said("\n\n".join(tag(s) for s in senders))


def reminder():
    return said("<system-reminder>\nA made-up reminder for the fixture.\n</system-reminder>", isMeta=True)


def feedback():
    return said("Stop hook feedback:\n[made-up hook]: rewrite the reply")


def assistant(content, stop):
    n = next(_ids)
    return rec("assistant", message={"id": f"msg_{n:04d}", "role": "assistant", "model": "made-up-model",
                                     "content": content, "stop_reason": stop})


def sent(to):
    """A SendMessage call and its tool result."""
    tid = f"toolu_{next(_ids):04d}"
    use = assistant([{"type": "tool_use", "id": tid, "name": "SendMessage",
                      "input": {"to": to, "summary": "round", "message": "The round notes are in the file."}}],
                    "tool_use")
    return [use, said([{"type": "tool_result", "tool_use_id": tid, "content": "Message sent."}],
                      toolUseResult={"success": True})]


def tool_step(size=None):
    """A Read call and its tool result (of `size` characters when given)."""
    tid = f"toolu_{next(_ids):04d}"
    use = assistant([{"type": "tool_use", "id": tid, "name": "Read", "input": {"file_path": "notes.md"}}], "tool_use")
    body = "y" * size if size else "1\tA made-up line of the notes file."
    return [use, said([{"type": "tool_result", "tool_use_id": tid, "content": body}], toolUseResult={"type": "text"})]


def attachment():
    return rec("attachment", attachment={"type": "hook_success", "hookName": "PostToolUse", "content": ""})


def blob(to):
    """An api-request-blob record holding a copy of a SendMessage call: never read as a call."""
    return rec("api-request-blob", message={"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_blob", "name": "SendMessage", "input": {"to": to}}]})


def thinking_end():
    return assistant([{"type": "thinking", "thinking": "A made-up thought.", "signature": "c2ln"}], "end_turn")


def text_end(text):
    return assistant([{"type": "text", "text": text}], "end_turn")


def mixed(sender):
    """A user record whose array holds a tool result and a text block with a message: a boundary record."""
    return said([{"type": "tool_result", "tool_use_id": "toolu_mixed", "content": "done"},
                 {"type": "text", "text": tag(sender)}])


def old():
    return said("<teammate-message teammate_id=\"team-lead\" summary=\"start\">\nStart.\n</teammate-message>")


def prev_turn(to=PEER):
    """The turn before this one: started by the main session's message, sent to the peer, ended with end_turn."""
    return [received(LEAD), reminder(), attachment(), *sent(to), blob(to), attachment(), thinking_end(),
            text_end("Round 1 went to the reviewer.")]


def prev_turn_to_all():
    """The turn before, sending to `main` and `team-lead` too: the main names are recipients in the read part, yet
    never known peers (C1b, so a main-name tag in this turn is never read as a peer's)."""
    rows = prev_turn()
    return rows[:-2] + [*sent(LEAD), *sent("main")] + rows[-2:]


def ending(kind, reply):
    """This turn's end records: none yet, the thinking record only, or the thinking and the text records (the text
    with other spacing than the reply, so the comparison folds spaces)."""
    if kind == "none":
        return []
    if kind == "thinking":
        return [thinking_end()]
    return [thinking_end(), text_end("  " + reply.replace("\n", "\n\n  ") + "\n")]


ENDINGS = ("none", "thinking", "text")

SENDS = {
    "none": lambda: [*tool_step(), attachment()],
    "main-only": lambda: [*sent(LEAD), attachment()],
    "peer": lambda: [*sent(PEER), attachment(), blob(PEER)],
    "peer-and-main": lambda: [*sent(LEAD), *sent(PEER)],
    "earlier-only": lambda: [*tool_step(), blob(PEER)],  # the turn before sent to the peer; this one sends nothing
}

TEXTS = {
    "short": "Round 2 went to peer-rev.\nIt asks for one more check.\nWaiting for its answer.",
    "six": "\n".join(f"Round note {i}." for i in range(1, 7)),
    "c301": ("Round 2 went to the peer for review. " * 10)[:301],
    "long": "\n".join(f"Round note {i}." for i in range(1, 32)),
}
SIX_MARKED = "\n".join(f"Round note {i} (read)." for i in range(1, 7))
MARKED_400 = "Round 2 went to peer-rev (ran).\n" + ("The notes are in the round file. " * 11)[:330] + "\nWaiting."

# C1: agent, this turn's SendMessage, last message, lean mode, stop_hook_active -> decision. `pass`; `peer:<hits>` the
# peer send-back; otherwise the send-back as before (`mark` no mark, `lines` over 30 lines).
C1_TABLE = """
teammate  none           short  on   no   mark
teammate  none           short  on   yes  pass
teammate  none           short  off  no   pass
teammate  none           short  off  yes  pass
teammate  none           six    on   no   mark
teammate  none           six    on   yes  pass
teammate  none           six    off  no   pass
teammate  none           six    off  yes  pass
teammate  none           c301   on   no   mark
teammate  none           c301   on   yes  pass
teammate  none           c301   off  no   pass
teammate  none           c301   off  yes  pass
teammate  none           long   on   no   lines+mark
teammate  none           long   on   yes  pass
teammate  none           long   off  no   pass
teammate  none           long   off  yes  pass
teammate  main-only      short  on   no   mark
teammate  main-only      short  on   yes  pass
teammate  main-only      short  off  no   pass
teammate  main-only      short  off  yes  pass
teammate  main-only      six    on   no   mark
teammate  main-only      six    on   yes  pass
teammate  main-only      six    off  no   pass
teammate  main-only      six    off  yes  pass
teammate  main-only      c301   on   no   mark
teammate  main-only      c301   on   yes  pass
teammate  main-only      c301   off  no   pass
teammate  main-only      c301   off  yes  pass
teammate  main-only      long   on   no   lines+mark
teammate  main-only      long   on   yes  pass
teammate  main-only      long   off  no   pass
teammate  main-only      long   off  yes  pass
teammate  peer           short  on   no   pass
teammate  peer           short  on   yes  pass
teammate  peer           short  off  no   pass
teammate  peer           short  off  yes  pass
teammate  peer           six    on   no   peer:lines
teammate  peer           six    on   yes  pass
teammate  peer           six    off  no   pass
teammate  peer           six    off  yes  pass
teammate  peer           c301   on   no   peer:chars
teammate  peer           c301   on   yes  pass
teammate  peer           c301   off  no   pass
teammate  peer           c301   off  yes  pass
teammate  peer           long   on   no   peer:lines+chars
teammate  peer           long   on   yes  pass
teammate  peer           long   off  no   pass
teammate  peer           long   off  yes  pass
teammate  peer-and-main  short  on   no   mark
teammate  peer-and-main  short  on   yes  pass
teammate  peer-and-main  short  off  no   pass
teammate  peer-and-main  short  off  yes  pass
teammate  peer-and-main  six    on   no   mark
teammate  peer-and-main  six    on   yes  pass
teammate  peer-and-main  six    off  no   pass
teammate  peer-and-main  six    off  yes  pass
teammate  peer-and-main  c301   on   no   mark
teammate  peer-and-main  c301   on   yes  pass
teammate  peer-and-main  c301   off  no   pass
teammate  peer-and-main  c301   off  yes  pass
teammate  peer-and-main  long   on   no   lines+mark
teammate  peer-and-main  long   on   yes  pass
teammate  peer-and-main  long   off  no   pass
teammate  peer-and-main  long   off  yes  pass
teammate  earlier-only   short  on   no   mark
teammate  earlier-only   short  on   yes  pass
teammate  earlier-only   short  off  no   pass
teammate  earlier-only   short  off  yes  pass
teammate  earlier-only   six    on   no   mark
teammate  earlier-only   six    on   yes  pass
teammate  earlier-only   six    off  no   pass
teammate  earlier-only   six    off  yes  pass
teammate  earlier-only   c301   on   no   mark
teammate  earlier-only   c301   on   yes  pass
teammate  earlier-only   c301   off  no   pass
teammate  earlier-only   c301   off  yes  pass
teammate  earlier-only   long   on   no   lines+mark
teammate  earlier-only   long   on   yes  pass
teammate  earlier-only   long   off  no   pass
teammate  earlier-only   long   off  yes  pass
lane      none           short  on   no   mark
lane      none           short  on   yes  pass
lane      none           short  off  no   pass
lane      none           short  off  yes  pass
lane      none           six    on   no   mark
lane      none           six    on   yes  pass
lane      none           six    off  no   pass
lane      none           six    off  yes  pass
lane      none           c301   on   no   mark
lane      none           c301   on   yes  pass
lane      none           c301   off  no   pass
lane      none           c301   off  yes  pass
lane      none           long   on   no   lines+mark
lane      none           long   on   yes  pass
lane      none           long   off  no   pass
lane      none           long   off  yes  pass
lane      main-only      short  on   no   mark
lane      main-only      short  on   yes  pass
lane      main-only      short  off  no   pass
lane      main-only      short  off  yes  pass
lane      main-only      six    on   no   mark
lane      main-only      six    on   yes  pass
lane      main-only      six    off  no   pass
lane      main-only      six    off  yes  pass
lane      main-only      c301   on   no   mark
lane      main-only      c301   on   yes  pass
lane      main-only      c301   off  no   pass
lane      main-only      c301   off  yes  pass
lane      main-only      long   on   no   lines+mark
lane      main-only      long   on   yes  pass
lane      main-only      long   off  no   pass
lane      main-only      long   off  yes  pass
lane      peer           short  on   no   mark
lane      peer           short  on   yes  pass
lane      peer           short  off  no   pass
lane      peer           short  off  yes  pass
lane      peer           six    on   no   mark
lane      peer           six    on   yes  pass
lane      peer           six    off  no   pass
lane      peer           six    off  yes  pass
lane      peer           c301   on   no   mark
lane      peer           c301   on   yes  pass
lane      peer           c301   off  no   pass
lane      peer           c301   off  yes  pass
lane      peer           long   on   no   lines+mark
lane      peer           long   on   yes  pass
lane      peer           long   off  no   pass
lane      peer           long   off  yes  pass
lane      peer-and-main  short  on   no   mark
lane      peer-and-main  short  on   yes  pass
lane      peer-and-main  short  off  no   pass
lane      peer-and-main  short  off  yes  pass
lane      peer-and-main  six    on   no   mark
lane      peer-and-main  six    on   yes  pass
lane      peer-and-main  six    off  no   pass
lane      peer-and-main  six    off  yes  pass
lane      peer-and-main  c301   on   no   mark
lane      peer-and-main  c301   on   yes  pass
lane      peer-and-main  c301   off  no   pass
lane      peer-and-main  c301   off  yes  pass
lane      peer-and-main  long   on   no   lines+mark
lane      peer-and-main  long   on   yes  pass
lane      peer-and-main  long   off  no   pass
lane      peer-and-main  long   off  yes  pass
lane      earlier-only   short  on   no   mark
lane      earlier-only   short  on   yes  pass
lane      earlier-only   short  off  no   pass
lane      earlier-only   short  off  yes  pass
lane      earlier-only   six    on   no   mark
lane      earlier-only   six    on   yes  pass
lane      earlier-only   six    off  no   pass
lane      earlier-only   six    off  yes  pass
lane      earlier-only   c301   on   no   mark
lane      earlier-only   c301   on   yes  pass
lane      earlier-only   c301   off  no   pass
lane      earlier-only   c301   off  yes  pass
lane      earlier-only   long   on   no   lines+mark
lane      earlier-only   long   on   yes  pass
lane      earlier-only   long   off  no   pass
lane      earlier-only   long   off  yes  pass
"""


def table_rows():
    return [tuple(line.split()) for line in C1_TABLE.strip().splitlines()]


def label(out) -> str:
    """The decision as a short word: `pass`, or the send-back's parts (`peer:` first for the peer send-back)."""
    if out is None or out.get("decision") != "block":
        return "pass"
    reason, parts = out["reason"], []
    if "is not an existing non-empty regular file" in reason:
        parts.append("pointer-path")
    if re.search(r"\b\d+-line return", reason):
        parts.append("lines")
    if re.search(r"\b\d+-character return", reason):
        parts.append("chars")
    if "No result line says how it was checked." in reason:
        parts.append("mark")
    return ("peer:" if PEER_WORDS in reason else "") + "+".join(parts)


REAL_RUN = subprocess.run


def no_repo_run(args, *more, **kw):
    """subprocess.run for a project folder outside any git repository (PeerCase.setUp checks that once): a git call
    gets git's answer there (exit 128, no output) without starting git, so thousands of in-process stop calls stay
    fast; any other command runs as it would."""
    if isinstance(args, (list, tuple)) and args and args[0] == "git":
        empty = "" if (kw.get("text") or kw.get("encoding") or kw.get("universal_newlines")) else b""
        if kw.get("check"):
            raise subprocess.CalledProcessError(128, args, empty, empty)
        return subprocess.CompletedProcess(args, 128, empty, empty)
    return REAL_RUN(args, *more, **kw)


def parent_hook():
    """The parent's hook_return.py (git show 0677f46) beside a copy of today's other scripts, loaded; None when the
    commit cannot be read (a clone without that history)."""
    proc = subprocess.run(["git", "-C", str(ROOT), "show", f"{PARENT}:scripts/hook_return.py"], capture_output=True)
    if proc.returncode != 0:
        return None
    folder = Path(tempfile.mkdtemp(prefix="msgcap-parent-"))
    shutil.copytree(SCRIPTS, folder / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    (folder / "scripts" / "hook_return.py").write_bytes(proc.stdout)
    return folder, load(folder / "scripts" / "hook_return.py", "hook_return_parent_msgcap")


# ======================================================================================================================
class PeerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        agents = self.home / ".claude" / "agents"
        agents.mkdir(parents=True)
        (agents / f"{WORKER}.md").write_text(f"---\nname: {WORKER}\ndescription: d\n---\n\n# {WORKER}\n\n## Return\n\n"
                                             f"{WORKER_RETURN}\n", encoding="utf-8")
        self.root = self.tmp / "state"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.subagents = self.tmp / "sess" / "subagents"
        self.subagents.mkdir(parents=True)
        self.transcript = self.subagents / f"agent-{AGENT}.jsonl"
        self.meta_file = self.subagents / f"agent-{AGENT}.meta.json"
        self.agent("teammate")
        self.lean(True)
        outside = REAL_RUN(["git", "-C", str(self.tmp), "rev-parse", "--show-toplevel"], capture_output=True)
        self.assertNotEqual(0, outside.returncode, "the temporary folder must lie outside any git repository")

    # --- state ------------------------------------------------------------------------------------------------------
    def lean(self, on):
        DS.lean_set(on, str(self.proj), root=str(self.root))

    def agent(self, kind):
        """The meta file: a teammate (its agent type is its lane name, its definition the meta's customAgentType) or
        a background lane (no taskKind)."""
        meta = ({"agentType": LANE, "taskKind": "in_process_teammate", "customAgentType": WORKER}
                if kind == "teammate" else {"agentType": WORKER})
        self.meta_file.write_text(json.dumps(meta), encoding="utf-8")

    def write(self, rows, place=None):
        lines = [r if isinstance(r, str) else json.dumps(r) for r in rows]
        (place or self.transcript).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def user_rules(self, text):
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    # --- running ----------------------------------------------------------------------------------------------------
    def payload(self, text, kind="teammate", active=False, own=True):
        data = {"session_id": SESSION, "transcript_path": str(self.tmp / "sess.jsonl"), "cwd": str(self.proj),
                "permission_mode": "default", "hook_event_name": "SubagentStop", "stop_hook_active": active,
                "agent_id": AGENT, "agent_type": LANE if kind == "teammate" else WORKER,
                "last_assistant_message": text, "background_tasks": [], "session_crons": []}
        if own:
            data["agent_transcript_path"] = str(self.transcript)
        return data

    def stop(self, data, hook=None):
        """(decision, stderr) of the stop point called in this process; the saved replies are removed after each
        call, so every call saves as `<agent>-1.md`. While the project folder is no repository, git calls get git's
        answer there without starting git (no_repo_run)."""
        err = io.StringIO()
        fast = mock.patch.object(subprocess, "run", no_repo_run) if not (self.proj / ".git").exists() \
            else contextlib.nullcontext()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), \
                contextlib.redirect_stderr(err), fast:
            out = (hook or HOOK).decide_stop(copy.deepcopy(data), str(self.root))
        shutil.rmtree(self.root / "returns", ignore_errors=True)
        return out, err.getvalue()

    def saved(self):
        return self.root / "returns" / SESSION / f"{AGENT}-1.md"

    def turn(self, send, end, reply, to=PEER):
        return [old(), *prev_turn(to), received(PEER), attachment(), *SENDS[send](), *ending(end, reply)]

    def c1_row(self, kind, send, text, lean, active, end):
        reply = TEXTS[text]
        self.agent(kind)
        self.lean(lean == "on")
        self.write(self.turn(send, end, reply))
        return self.payload(reply, kind, active == "yes")


# ======================================================================================================================
class DecisionTableTests(PeerCase):
    """C1: the table above, each row with no end record, the thinking record only, and both end records."""

    def test_c1_every_row_of_the_table(self):
        rows = table_rows()
        self.assertEqual(160, len(rows))
        self.assertEqual(160, len(set(r[:5] for r in rows)))
        for kind, send, text, lean, active, want in rows:
            for end in ENDINGS:
                with self.subTest(kind=kind, send=send, text=text, lean=lean, active=active, end=end):
                    out, _ = self.stop(self.c1_row(kind, send, text, lean, active, end))
                    self.assertEqual(want, label(out))

    def test_c1_the_peer_send_back_names_the_turn_the_limits_and_the_full_text_line(self):
        out, _ = self.stop(self.c1_row("teammate", "peer", "c301", "on", "no", "none"))
        reason = out["reason"]
        self.assertTrue(reason.startswith(HOOK.HOOK_MARK), reason)
        for needle in (PEER_WORDS, "301-character return", "5 lines and 300 characters",
                       "do not apply to this turn", "SendMessage", f"full text: {self.saved()}",
                       "counts toward the limit", "Then finish again."):
            self.assertIn(needle, reason)
        for absent in ("No result line says how it was checked.", "return file:"):
            self.assertNotIn(absent, reason)

    def test_c1_a_short_unmarked_reply_passes_in_a_peer_turn_and_goes_back_for_marks_otherwise(self):
        reply = TEXTS["short"]
        self.write(self.turn("peer", "none", reply))
        self.assertEqual("pass", label(self.stop(self.payload(reply))[0]))
        self.write(self.turn("main-only", "none", reply))
        out, _ = self.stop(self.payload(reply))
        self.assertEqual("mark", label(out))
        self.assertNotIn(PEER_WORDS, out["reason"])

    def test_c1_after_the_last_boundary_record_pair(self):
        """end_turn, peer message, SendMessage to the peer, tool result, peer message, end: nothing was sent after the
        second message, so the turn is not masked; with a SendMessage after it, it is."""
        reply = TEXTS["short"]
        for end in ENDINGS:
            with self.subTest(end=end):
                self.write([old(), *prev_turn(), received(PEER), *sent(PEER), received(PEER), *ending(end, reply)])
                self.assertEqual("mark", label(self.stop(self.payload(reply))[0]))
                self.write([old(), *prev_turn(), received(PEER), *sent(PEER), received(PEER), *sent(PEER),
                            *ending(end, reply)])
                self.assertEqual("pass", label(self.stop(self.payload(reply))[0]))

    def test_c1_a_reply_with_a_return_file_line_keeps_the_pointer_check(self):
        reply = "Round 2 went to peer-rev.\nreturn file: missing-return.md\nNext: wait for it."
        for end in ENDINGS:
            with self.subTest(end=end):
                self.write(self.turn("peer", end, reply))
                out, _ = self.stop(self.payload(reply))
                self.assertEqual("pointer-path+mark", label(out))
        made = self.proj / "round-return.md"
        made.write_text("The whole return.\n", encoding="utf-8")
        reply = "Round 2 went to peer-rev (read).\nreturn file: round-return.md\nNext: wait."
        self.write(self.turn("peer", "none", reply))
        self.assertEqual("pass", label(self.stop(self.payload(reply))[0]))
        long = "\n".join(f"Round note {i} (read)." for i in range(1, 10)) + "\nreturn file: round-return.md"
        self.write(self.turn("peer", "none", long))
        out, _ = self.stop(self.payload(long))
        self.assertEqual("lines", label(out))
        self.assertIn("is a pointer, limited to 8 lines", out["reason"])


# ======================================================================================================================
SENDER_KINDS = ("main", "lead", "known", "unknown", "untagged", "outside", "blank")
FILLERS = {"none": lambda: [], "tool-result": lambda: tool_step(), "reminder-and-feedback": lambda: [reminder(),
                                                                                                    feedback()]}
BLANK = "  \n\t "  # a boundary record with no tag and only whitespace


def part(kind):
    return {"main": lambda: tag("main"), "lead": lambda: tag(LEAD), "known": lambda: tag(PEER),
            "unknown": lambda: tag(STRANGER), "untagged": lambda: "A note with no tag.",
            "outside": lambda: tag(PEER) + "\nA line outside the tag.", "blank": lambda: BLANK}[kind]()


def sender_records(seq, bundle, filler):
    """The boundary records of `seq`: bundled, the tagged and untagged parts share one record and each `blank` is a
    record of its own after it (whitespace inside a bundle is no record); else one record each."""
    if bundle:
        joined = [k for k in seq if k != "blank"]
        out = [said("\n\n".join(part(k) for k in joined)), *FILLERS[filler]()] if joined else []
        for _ in range(len(seq) - len(joined)):
            out += [said(BLANK), *FILLERS[filler]()]
        return out
    out = []
    for k in seq:
        out += [said(part(k)), *FILLERS[filler]()]
    return out


class SenderTableTests(PeerCase):
    """C1b: every order of 1 to 3 senders, bundled in one record or one record each, with or without other records
    between; the one rule: masked only when every sender is the known peer and no boundary record lacks a tag."""

    def test_c1b_generated_sender_table(self):
        seen = 0
        for size in (1, 2, 3):
            for seq in itertools.product(SENDER_KINDS, repeat=size):
                for bundle in (True, False):
                    for filler in FILLERS:
                        want = ("peer:lines" if all(k == "known" for k in seq) and filler != "reminder-and-feedback"
                                else "pass")
                        for end in ("none", "text"):
                            with self.subTest(seq=seq, bundle=bundle, filler=filler, end=end):
                                self.write([old(), *prev_turn_to_all(), *sender_records(seq, bundle, filler),
                                            *sent(PEER), attachment(), *ending(end, SIX_MARKED)])
                                self.assertEqual(want, label(self.stop(self.payload(SIX_MARKED))[0]))
                            seen += 1
        self.assertEqual((7 + 49 + 343) * 2 * 3 * 2, seen)

    def test_c1b_monotonic_one_more_boundary_record_only_lifts_the_mask(self):
        others = {"main": lambda: said(part("main")), "lead": lambda: said(part("lead")),
                  "unknown": lambda: said(part("unknown")), "untagged": lambda: said(part("untagged")),
                  "outside": lambda: said(part("outside")), "reminder": reminder, "feedback": feedback,
                  "mixed-lead": lambda: mixed(LEAD), "blank": lambda: said(BLANK),
                  "blank-block": lambda: said([{"type": "text", "text": BLANK}])}
        tried = 0
        for size in (1, 2, 3):
            for end in ("none", "text"):
                head = [old(), *prev_turn_to_all()]
                rows = head + sender_records(("known",) * size, False, "none") + [*sent(PEER), attachment(),
                                                                                   *ending(end, SIX_MARKED)]
                self.write(rows)
                self.assertEqual("peer:lines", label(self.stop(self.payload(SIX_MARKED))[0]))
                for at in range(len(head), len(rows) + 1):
                    for name, make in others.items():
                        with self.subTest(size=size, end=end, at=at, added=name):
                            self.write(rows[:at] + [make()] + rows[at:])
                            self.assertEqual("pass", label(self.stop(self.payload(SIX_MARKED))[0]))
                        tried += 1
        self.assertGreater(tried, 200)


# ======================================================================================================================
class CannotJudgeTests(PeerCase):
    """C2: teammate meta, lean mode on, stop_hook_active false, a marked reply of 301 to 2500 characters: the small
    limits would send it back, the usual ones pass it."""

    def setUp(self):
        super().setUp()
        self.assertTrue(300 < len(MARKED_400) <= 2500 and MARKED_400.count("\n") == 2)

    def peer_rows(self, to=PEER, back=PEER):
        return [old(), *prev_turn(to), received(PEER), attachment(), *sent(back), attachment()]

    def judged(self, data=None):
        out, err = self.stop(data or self.payload(MARKED_400))
        return label(out), err

    def test_c2_no_agent_transcript_path_finds_the_transcript_by_the_meta_rule(self):
        self.write(self.peer_rows())
        self.assertEqual("peer:chars", self.judged(self.payload(MARKED_400, own=False))[0])

    def test_c2_no_file_on_either_path_keeps_the_usual_judgement_with_one_line(self):
        for own in (False, True):
            with self.subTest(own=own):
                self.transcript.unlink(missing_ok=True)
                verdict, err = self.judged(self.payload(MARKED_400, own=own))
                self.assertEqual("pass", verdict)
                self.assertIn("hook_return: peer turn not judged (transcript missing)", err)
                self.assertNotIn(str(self.tmp), err)

    def test_c2_an_unreadable_transcript_keeps_the_usual_judgement(self):
        self.transcript.mkdir()
        verdict, err = self.judged()
        self.assertEqual("pass", verdict)
        self.assertIn("hook_return: peer turn not judged (transcript unreadable)", err)
        self.transcript.rmdir()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.transcript)
            verdict, err = self.judged()
            self.assertEqual("pass", verdict)
            self.assertIn("transcript unreadable", err)

    def test_c2_a_line_that_is_not_json_outside_this_turn_is_skipped(self):
        rows = self.peer_rows()
        rows.insert(3, "{not json")
        self.write(rows)
        self.assertEqual("peer:chars", self.judged()[0])

    def test_c2_a_line_that_is_not_json_or_not_utf8_inside_this_turn_lifts_the_mask(self):
        for odd in ("{not json", None):
            with self.subTest(odd=odd):
                rows = self.peer_rows()
                start = len(rows) - 3  # after the peer message, before the SendMessage
                rows.insert(start, odd if odd is not None else "")
                self.write(rows)
                if odd is None:  # a line of bytes that are not UTF-8
                    data = self.transcript.read_bytes().split(b"\n")
                    data[start] = b'{"type": "user", "message": {"content": "\xff\xfe"}}'
                    self.transcript.write_bytes(b"\n".join(data))
                self.assertEqual("pass", self.judged()[0])

    def test_c2_an_unknown_record_shape_inside_this_turn_lifts_the_mask(self):
        shapes = ("[1, 2]", json.dumps(rec("user", message={"role": "user", "content": 7})),
                  json.dumps(rec("user", message="text")), json.dumps(rec("user", message={"content": []})),
                  json.dumps(rec("user", message={"content": ["text"]})))
        for shape in shapes:
            with self.subTest(shape=shape[:40]):
                rows = self.peer_rows()
                rows.insert(len(rows) - 3, shape)
                self.write(rows)
                self.assertEqual("pass", self.judged()[0])

    def test_c2_a_transcript_over_2_mib_is_read_from_its_end_and_its_cut_first_line_dropped(self):
        big = said([{"type": "tool_result", "tool_use_id": "toolu_old", "content": "y" * (3 * 1024 * 1024)}])
        self.write([big, *self.peer_rows()[1:]])
        self.assertGreater(self.transcript.stat().st_size, TAIL)
        self.assertEqual("peer:chars", self.judged()[0])

    def test_c2_a_boundary_outside_the_read_part_keeps_the_usual_judgement(self):
        rows = [old(), *prev_turn(), received(PEER), *tool_step(TAIL + 4096), *sent(PEER), attachment()]
        self.write(rows)
        self.assertEqual("pass", self.judged()[0])

    def test_c2_recipients_with_a_ref(self):
        self.write(self.peer_rows(to=f"{PEER} [r1]", back=f" {PEER} [r1] "))
        self.assertEqual("peer:chars", self.judged()[0])
        self.write(self.peer_rows(to=f"{PEER} [r1]", back=f"{LEAD} [r2]"))
        self.assertEqual("pass", self.judged()[0])

    def test_c2_a_turn_sent_to_team_lead_only(self):
        self.write(self.peer_rows(back=LEAD))
        self.assertEqual("pass", self.judged()[0])

    def test_c2_a_mixed_array_with_a_team_lead_message_is_a_boundary_record(self):
        rows = self.peer_rows()
        rows.insert(len(rows) - 3, mixed(LEAD))
        self.write(rows)
        self.assertEqual("pass", self.judged()[0])

    def test_c2_an_end_record_that_differs_from_the_reply(self):
        self.write(self.peer_rows() + [thinking_end(), text_end("Another reply than the one in the input.")])
        self.assertEqual("pass", self.judged()[0])
        self.write(self.peer_rows() + [thinking_end(), text_end(MARKED_400)])
        self.assertEqual("peer:chars", self.judged()[0])

    def test_c2_tags_whose_counts_differ_lift_the_mask(self):
        rows = self.peer_rows()
        nested = ('<teammate-message teammate_id="peer-rev" summary="a">\n'
                  '<teammate-message teammate_id="peer-rev" summary="b">\nRound 2.\n</teammate-message>')
        for text in (tag(PEER) + "\n<teammate-message teammate_id=\"peer-rev\">", nested):
            with self.subTest(text=text[-30:]):
                rows[-5] = said(text)
                self.write(rows)
                self.assertEqual("pass", self.judged()[0])

    def test_c2_many_opening_tag_parts_without_a_closing_bracket_are_judged_within_a_second(self):
        """An opening tag part that never meets `>`: 60,000 of them in one received message (about 1.1 million
        characters) are judged, not masked, within one second (the scan is linear)."""
        flood = "<teammate-message " * 60000
        self.write([old(), *prev_turn(), said(flood), *sent(PEER), attachment()])
        self.assertLess(self.transcript.stat().st_size, TAIL)  # the whole message is in the read part
        data = self.payload(MARKED_400)
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            started = time.monotonic()
            found = HOOK.peer_turn(data, MARKED_400)
            spent = time.monotonic() - started
        self.assertFalse(found)
        self.assertLess(spent, 1.0)

    def test_c2_an_unreadable_lean_state_is_judged_as_the_parent_with_its_warning(self):
        self.write(self.peer_rows())
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        out, _ = self.stop(self.payload(MARKED_400))
        self.assertEqual("pass", label(out))
        self.assertIn("lean state unreadable", out["systemMessage"])
        short_unmarked = TEXTS["six"]
        out, _ = self.stop(self.payload(short_unmarked))
        self.assertEqual("mark", label(out))
        self.assertIn("systemMessage", out)


# ======================================================================================================================
REF_RULE = re.compile(r"\s+\[[^\[\]]*\]\Z")  # hook_agent rule 7's recipient rule, the oracle for recipient()


def call(to=None, keep=True, **input_extra):
    """A SendMessage call (its input without `to` when `to` is None and keep is False) and nothing else."""
    tid = f"toolu_{next(_ids):04d}"
    data = dict({"summary": "round", "message": "The round notes are in the file."}, **input_extra)
    if keep:
        data["to"] = to
    return tid, assistant([{"type": "tool_use", "id": tid, "name": "SendMessage", "input": data}], "tool_use")


def result_for(tid, error=False, success=True):
    block = {"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": "{\"success\":true}"}]}
    if error:
        block["is_error"] = True
    return said([block], toolUseResult={"success": success})


class ExternalReviewTests(PeerCase):
    """Fix pass 2: the outside review's received findings, each first written as an input that the gate must leave to
    the usual judgement (the marked 400-character reply passes), beside a control the gate masks."""

    peer_rows = CannotJudgeTests.peer_rows
    judged = CannotJudgeTests.judged

    def with_this_turn(self, *middle):
        return [old(), *prev_turn(), received(PEER), attachment(), *middle, attachment()]

    def test_h2_the_teammate_id_attribute_is_read_by_its_exact_name_and_once(self):
        cases = {
            "data- prefix": '<teammate-message data-teammate_id="peer-rev" teammate_id="main">\nNote.\n'
                            '</teammate-message>',
            "data- prefix only": '<teammate-message data-teammate_id="peer-rev">\nNote.\n</teammate-message>',
            "two ids": '<teammate-message teammate_id="peer-rev" teammate_id="peer-rev">\nNote.\n</teammate-message>',
            "no id": '<teammate-message summary="peer-rev">\nNote.\n</teammate-message>',
            "other tag name": '<teammate-message-x teammate_id="peer-rev">\nNote.\n</teammate-message>',
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.write([old(), *prev_turn(), said(text), *sent(PEER), attachment()])
                self.assertEqual("pass", self.judged()[0])
        control = '<teammate-message summary="s" teammate_id="peer-rev" color="blue">\nNote.\n</teammate-message>'
        self.write([old(), *prev_turn(), said(control), *sent(PEER), attachment()])
        self.assertEqual("peer:chars", self.judged()[0])

    def test_h4_a_sendmessage_without_a_usable_to_lifts_the_mask(self):
        for name, (to, keep) in {"no to": (None, False), "to not text": (5, True), "to blank": ("   ", True),
                                 "to null": (None, True)}.items():
            with self.subTest(name):
                tid, use = call(to, keep)
                self.write(self.with_this_turn(use, result_for(tid), *sent(PEER)))
                self.assertEqual("pass", self.judged()[0])

    def test_h5_a_failed_or_unanswered_sendmessage_lifts_the_mask(self):
        tid, use = call(PEER)
        cases = {"is_error": [use, result_for(tid, error=True)], "success false": [use, result_for(tid, success=False)],
                 "no result": [use]}
        for name, middle in cases.items():
            with self.subTest(name):
                self.write(self.with_this_turn(*middle))
                self.assertEqual("pass", self.judged()[0])
            with self.subTest(name + ", before a good send"):
                self.write(self.with_this_turn(*middle, *sent(PEER)))
                self.assertEqual("pass", self.judged()[0])
        self.write(self.with_this_turn(use, result_for(tid)))
        self.assertEqual("peer:chars", self.judged()[0])

    def test_h6_lines_are_split_on_newline_only_and_a_blank_line_in_this_turn_lifts_the_mask(self):
        for odd in ("\x0b", "", "   ", "\x0c", "\x1c"):
            with self.subTest(odd=repr(odd)):
                rows = self.peer_rows()
                rows.insert(len(rows) - 3, odd)
                self.write(rows)
                self.assertEqual("pass", self.judged()[0])
        rows = self.peer_rows()
        rows.insert(3, "")  # a blank line outside this turn is skipped like any odd line there
        self.write(rows)
        self.assertEqual("peer:chars", self.judged()[0])

    def test_h7_recipient_reads_the_ref_from_the_right_once(self):
        long = "peer" + " " * 100000 + "rev"
        started = time.monotonic()
        self.assertEqual(long, HOOK.recipient(long))
        self.assertLess(time.monotonic() - started, 0.1)
        for to in ("peer-rev [r1]", " peer-rev  [r1] ", "[r1]", "peer-rev [a]b]", "peer-rev[r1]", "peer-rev [x] [y]",
                   "peer-rev [", "peer-rev ]", "peer-rev\t[r1]", "peer-rev []", "  ", "peer-rev [[r1]"):
            with self.subTest(to=to):
                want = REF_RULE.sub("", to.strip()).strip() or None
                self.assertEqual(want, HOOK.recipient(to))

    def test_h9_a_meta_with_another_task_kind_is_not_a_teammate(self):
        self.write(self.peer_rows())
        self.assertEqual("peer:chars", self.judged()[0])
        for kind in ("local_agent", "remote_agent", "in_process_teammate "):
            with self.subTest(kind=kind):
                self.meta_file.write_text(json.dumps({"agentType": LANE, "taskKind": kind,
                                                      "customAgentType": WORKER}), encoding="utf-8")
                self.assertEqual("pass", self.judged()[0])


# ======================================================================================================================
class ParentTests(PeerCase):
    """C3: the parent's hook_return.py gives the same decision for every row that is not a peer handoff turn; the peer
    rows are the only ones that differ. Set MSGCAP_C3_OUT to a file path to write the side-by-side table there."""

    @classmethod
    def setUpClass(cls):
        found = parent_hook()
        if found is None:
            raise unittest.SkipTest(f"commit {PARENT} is not in this clone")
        cls.parent_folder, cls.parent = found

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.parent_folder, ignore_errors=True)

    def compare(self, name, data, report):
        mine, _ = self.stop(data)
        theirs, _ = self.stop(data, self.parent)
        report.append(f"{name:<58} parent {label(theirs):<16} now {label(mine)}")
        return mine, theirs

    def test_c3_rows_that_are_not_peer_turns_match_the_parent(self):
        report, differ = [], []
        for kind, send, text, lean, active, want in table_rows():
            for end in ("none", "text"):
                data = self.c1_row(kind, send, text, lean, active, end)
                mine, theirs = self.compare(f"C1 {kind} {send} {text} {lean} {active} {end}", data, report)
                if kind == "teammate" and lean == "on" and active == "no" and send == "peer":
                    differ.append(report[-1])
                    self.assertNotEqual(mine, theirs)
                else:
                    self.assertEqual(theirs, mine, report[-1])
        cases = {
            "C2 transcript missing": ([], {}),
            "C2 boundary outside the read part": ([old(), *prev_turn(), received(PEER), *tool_step(TAIL + 4096),
                                                   *sent(PEER), attachment()], {}),
            "C2 sent to team-lead only": ([old(), *prev_turn(), received(PEER), *sent(LEAD)], {}),
            "C2 not json inside this turn": ([old(), *prev_turn(), received(PEER), "{not json", *sent(PEER)], {}),
            "C2 mixed array with team-lead": ([old(), *prev_turn(), received(PEER), mixed(LEAD), *sent(PEER)], {}),
            "C2 end record differs": ([old(), *prev_turn(), received(PEER), *sent(PEER), thinking_end(),
                                       text_end("Another reply.")], {}),
            "C1 pointer reply in a peer turn": ([old(), *prev_turn(), received(PEER), *sent(PEER)],
                                                {"last_assistant_message": "Round 2 went on.\nreturn file: no.md"}),
        }
        for name, (rows, change) in cases.items():
            for text in (MARKED_400, TEXTS["six"], TEXTS["long"]):
                if rows:
                    self.write(rows)
                else:
                    self.transcript.unlink(missing_ok=True)
                data = dict(self.payload(text), **change)
                mine, theirs = self.compare(f"{name} ({len(text)} chars)", data, report)
                self.assertEqual(theirs, mine, report[-1])
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        self.write([old(), *prev_turn(), received(PEER), *sent(PEER)])
        for text in (MARKED_400, TEXTS["six"]):
            mine, theirs = self.compare(f"C2 unreadable lean state ({len(text)} chars)", self.payload(text), report)
            self.assertEqual(theirs, mine, report[-1])
        self.assertEqual(4 * 2, len(differ))  # teammate x peer x 4 texts x 2 endings
        target = os.environ.get("MSGCAP_C3_OUT")
        if target:
            Path(target).write_text("\n".join(report) + "\n", encoding="utf-8")


# ======================================================================================================================
class LimitKeyTests(PeerCase):
    """C4: `peer_return_lines` and `peer_return_chars`, read as the other lean limits but from their own table."""

    def put(self, place, text):
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text, encoding="utf-8")
        return place

    def test_c4_defaults_layers_cap_and_bad_values(self):
        self.assertEqual({"peer_return_lines": 5, "peer_return_chars": 300}, RL.PEER_LIMITS)
        self.assertEqual((dict(RL.PEER_LIMITS), []), RL.peer_limits([None]))
        user = self.put(self.tmp / "u" / "devenv.local.md", "## lean-limits\npeer_return_lines: 7\n"
                                                             "peer_return_chars: 400\n")
        proj = self.put(self.tmp / "p" / "devenv.local.md", "## lean-limits\npeer_return_chars: 250\n")
        self.assertEqual(({"peer_return_lines": 7, "peer_return_chars": 400}, []), RL.peer_limits([user]))
        self.assertEqual(({"peer_return_lines": 7, "peer_return_chars": 250}, []), RL.peer_limits([user, proj]))
        capped = self.put(self.tmp / "c" / "devenv.local.md", "## lean-limits\npeer_return_lines: 21\n"
                                                               "peer_return_chars: 5000\n")
        values, warns = RL.peer_limits([capped])
        self.assertEqual({"peer_return_lines": 20, "peer_return_chars": 1200}, values)
        self.assertEqual(2, len(warns))
        self.assertIn("over the cap 20", warns[0])
        self.assertIn("over the cap 1200", warns[1])
        bad = self.put(self.tmp / "b" / "devenv.local.md", "## lean-limits\npeer_return_lines: many\n")
        values, warns = RL.peer_limits([user, bad])
        self.assertEqual(7, values["peer_return_lines"])
        self.assertEqual(1, len(warns))
        self.assertIn("not a positive integer", warns[0])

    def test_c4_limits_neither_warns_about_nor_returns_the_two_keys(self):
        both = self.put(self.tmp / "l" / "devenv.local.md", "## lean-limits\npeer_return_lines: 6\n"
                                                             "peer_return_chars: 320\nreturn_lines: 30\n")
        self.assertEqual((RL.DEFAULT_LIMITS, []), RL.limits([both]))
        self.assertNotIn("peer_return_lines", RL.DEFAULT_LIMITS)
        unknown = self.put(self.tmp / "k" / "devenv.local.md", "## lean-limits\npeer_return_words: 6\n")
        self.assertEqual(1, len(RL.limits([unknown])[1]))
        self.assertEqual([], RL.peer_limits([unknown])[1])

    def test_c4_the_stop_point_takes_the_layers_and_the_smaller_return_limits(self):
        def verdict(reply):
            self.write([old(), *prev_turn(), received(PEER), *sent(PEER)])
            out, err = self.stop(self.payload(reply))
            return label(out), (out or {}).get("reason", ""), err

        self.user_rules("## lean-limits\npeer_return_lines: 8\npeer_return_chars: 600\n")
        seven = "\n".join(f"Round note {i}." for i in range(1, 8))
        self.assertEqual("pass", verdict(seven)[0])
        self.assertEqual("peer:chars", verdict("x" * 601)[0])
        subprocess.run(["git", *GIT_ID, "init", "-q", str(self.proj)], check=True, capture_output=True)
        self.put(self.proj / ".claude" / "devenv.local.md", "## lean-limits\npeer_return_lines: 6\n")
        got, reason, _ = verdict(seven)
        self.assertEqual("peer:lines", got)
        self.assertIn("6 lines and 600 characters", reason)
        self.user_rules("## lean-limits\nreturn_lines: 3\nreturn_chars: 200\n")
        got, reason, _ = verdict("Round 2.\nTo peer-rev.\nWait.\nDone.")
        self.assertEqual("peer:lines", got)
        self.assertIn("3 lines and 200 characters", reason)
        self.assertEqual("peer:chars", verdict("x" * 201)[0])
        self.user_rules("## lean-limits\npeer_return_lines: 99\n")
        got, reason, err = verdict(seven)
        self.assertEqual("peer:lines", got)
        self.assertIn("over the cap 20", err)


if __name__ == "__main__":
    unittest.main()
