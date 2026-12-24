"""Tests for the `## baseline-skip` section as a user-only section (hook_read.py, evidence_seal.py) and for the usage
lines of a stop and a hand-back: which placed file blocked, what came back after a block, and what no check judged.

Every hook runs as its own process with a temporary HOME and a temporary state folder, so neither the real home nor the
real record is read or written. A call the read hook judges is never run: what it would do is written by the test.
"""
import contextlib
import errno
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import test_hook_verdicts as verdicts  # noqa: E402  the helpers only; no class with tests is a name here
import test_placed as placed  # noqa: E402

SID, OTHER_SID = verdicts.SESSION, "0e0e0e0e-1111-4222-8333-666666666666"
RULE, COMMAND = placed.KINDS[1], placed.KINDS[2]
TEXTS = {k: f"placed {k}\n" for k in placed.KINDS}
SECTION = f"## baseline-skip\n- file: {RULE}\n"
REST = "## values\n- a: 1\n"
OFF = "## context-guard\n- off: true\n"
LAYER, OLDER = "~/.claude/devenv.local.md", "~/.claude/handoff-rules.local.md"
SIX = ("context-guard", "lane-ledger", "project-off", "dispatch-check", "review-rounds", "cross-verify")
LONG = "\n".join(f"- item {n} (read)" for n in range(60))  # over the line limit of a return
hook_context, hook_read, seal = placed.hook_context, placed.hook_read, placed.seal
lanes = verdicts.stops.lane_ledger


class Home(unittest.TestCase):
    """One temporary HOME with an install record of TEXTS, one session and developer mode on."""

    def setUp(self):
        self.fresh()

    def fresh(self, layer=None, files=None, outside=False):
        """New folders: `files` over TEXTS on disk, `layer` as the user layer, and the session's evidence seal; with
        `outside`, a transcript that is not under the projects folder, so the session has no seal."""
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in verdicts.CLEARED:
            os.environ.pop(name, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.work, self.data = self.tmp / "home", self.tmp / "work", self.tmp / "data"
        os.environ.update(HOME=str(self.home), USERPROFILE=str(self.home))
        self.claude = self.home / ".claude"
        self.state = self.claude / "state"
        self.work.mkdir()
        self.turns = 0
        self.layer, self.older = self.claude / "devenv.local.md", self.claude / "handoff-rules.local.md"
        folder = self.tmp / "elsewhere" if outside else self.claude / "projects" / "-tmp-work"
        self.transcript = placed.put(folder / f"{SID}.jsonl", "")
        self.new_turn()
        for key, text in dict(TEXTS, **(files or {})).items():
            placed.put(self.claude / key, text)
        record = placed.PlacedFileGuardTests.recorded(TEXTS)
        placed.put(self.state / "devenv-baseline.json", json.dumps(record))
        if layer is not None:
            placed.put_bytes(self.layer, layer if isinstance(layer, bytes) else layer.encode("utf-8"))
        verdicts.dev_mode(self.state)
        self.assertIsNone(seal.start(dict(self.input(), source="startup"), self.state, self.home))
        self.assertEqual(not outside, seal.seal_path(self.state, SID).is_file())

    # --- the hooks -----------------------------------------------------------------------------------------
    def input(self, **more):
        return {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.work), **more}

    def new_turn(self):
        self.turns += 1
        with open(self.transcript, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "uuid": f"u-{self.turns}", "origin": {"kind": "human"},
                                 "turnOrigin": "human", "timestamp": "2026-11-11T00:00:00Z",
                                 "message": {"content": "go on"}}) + "\n")

    def call(self, hook, args, data):
        """(the refusal's text or None, the whole answer, the usage lines this call left as (mode, reasons))."""
        before = len(self.lines())
        proc = verdicts.run(hook, args, data, self.home, self.work)
        self.assertEqual(0, proc.returncode, proc.stderr)
        text, out = verdicts.answer(proc)
        return text, out, [(line["mode"], line["reasons"]) for line in self.lines()[before:]]

    def lines(self):
        return verdicts.usage.usage_lines(self.state / "usage")

    def stop(self, chained=False, turn=None, **more):
        """One stop, the first of a new turn unless it is chained."""
        if not chained and turn is None:
            self.new_turn()
        return self.call("hook_context.py", ["--root", self.state, "--home", self.home],
                         self.input(hook_event_name="Stop", stop_hook_active=chained, **more))

    def blocks(self, *codes, **kw):
        text, _, lines = self.stop(**kw)
        self.assertIsNotNone(text, "the stop was let through")
        self.assertEqual([("block", list(codes))], lines, text)
        return text

    def passes(self, reasons=None, **kw):
        text, out, lines = self.stop(**kw)
        self.assertIsNone(text)
        self.assertEqual([("pass", reasons)], lines)
        return out

    def quiet(self, reasons=None, **kw):
        self.assertEqual({}, self.passes(reasons, **kw))

    def judge(self, tool, subagent=False, **tool_input):
        """The read hook's refusal text for one call, or None."""
        more = placed.SUB if subagent else {}
        return self.call("hook_read.py", ["--root", self.claude],
                         self.input(hook_event_name="PreToolUse", tool_name=tool, tool_input=tool_input, **more))[0]

    def handback(self, text, **more):
        return self.call("hook_return.py", ["handback", "--data", self.data, "--root", self.state],
                         self.input(**{"hook_event_name": "PreToolUse", "tool_name": "SubagentHandback",
                                       "tool_input": {"message": text}, **placed.SUB, **more}))

    # --- what happens between them -------------------------------------------------------------------------
    def change(self, key, text="changed in the session\n"):
        placed.put(self.claude / key, text)

    def waiting_row(self, kind="none", evidence=""):
        lanes.append_event(lanes.ledger_file(self.state, lanes.project_key(self.work)),
                           {"op": "add", "session": SID, "ts": time.time(), "name": "wu-3",
                            "blockers": [{"kind": kind, "evidence": evidence}]})

    def reseal(self, digest, settled):
        """The user layer's entry of the seal as an engine that sealed `digest` left it; `settled` false is a file the
        next stop reads again."""
        path = seal.seal_path(self.state, SID)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["files"][str(self.layer)].update(digest=digest, settled=settled)
        path.write_text(json.dumps(data), encoding="utf-8")


# --- (a), (b): only the user writes the section ----------------------------------------------------------------------
class SectionGuardTests(Home):
    def refused(self, tool, **tool_input):
        for subagent in (False, True):
            with self.subTest(tool=tool, input=tool_input, subagent=subagent):
                text = self.judge(tool, subagent, **tool_input)
                self.assertIn("the `## baseline-skip` section", text or "passed")
                self.assertIn("Other sections of the file can still be edited", text)

    def allowed(self, tool, **tool_input):
        for subagent in (False, True):
            with self.subTest(allowed=tool, input=tool_input, subagent=subagent):
                self.assertIsNone(self.judge(tool, subagent, **tool_input))

    def test_a_a_write_or_edit_that_makes_changes_or_removes_the_section_is_refused(self):
        whole, path = f"{REST}\n{SECTION}", str(self.layer)
        self.refused("Write", file_path=path, content=SECTION)  # the file is not there yet
        placed.put(self.layer, REST)
        self.refused("Write", file_path=path, content=whole)
        self.refused("Edit", file_path=path, old_string=REST, new_string=whole)
        placed.put(self.layer, whole)
        for old, new in ((RULE, COMMAND), (SECTION, SECTION + f"- file: {COMMAND}\n"), (SECTION, ""),
                         ("## baseline-skip", "## baseline-skipped")):
            self.refused("Edit", file_path=path, old_string=old, new_string=new)
            self.refused("Write", file_path=path, content=whole.replace(old, new))
        # another section of the same file, and the project layer's section, which nothing reads
        self.allowed("Edit", file_path=path, old_string="- a: 1", new_string="- a: 2")
        self.allowed("Write", file_path=path, content=f"{SECTION}\n{REST}")
        self.allowed("Write", file_path=str(self.work / ".claude" / "devenv.local.md"), content=whole)
        placed.put(self.layer, REST)
        self.allowed("Edit", file_path=path, old_string="- a: 1", new_string="- a: 2")

    def test_a_a_bash_command_with_a_word_of_the_section_is_refused(self):
        placed.put(self.layer, f"{REST}\n{SECTION}")
        for command in (f"cat >> {LAYER} <<'EOF'\n## baseline-skip\n- file: {RULE}\nEOF",
                        f"printf '\\n## baseline-skip\\n- file: {RULE}\\n' >> {LAYER}",
                        f"printf '%s\\n' '- file: {COMMAND}' >> {LAYER}",  # a line at the end of the section
                        f"printf '*  file : {COMMAND}\\n' >> {self.layer}", f"echo '+ file: {COMMAND}' >> {LAYER}",
                        f"sed -i '' 's|- file: {RULE}|- file: {COMMAND}|' {LAYER}",
                        f"sed -i '' '/baseline-skip/,$d' {LAYER}",
                        f"python3 -c \"open('{self.layer}', 'a').write('- file: {COMMAND}')\"",
                        f"printf -- '- file: {COMMAND}\\n' >> {LAYER}",
                        f"printf 'x\\n  - file: {COMMAND}\\n' >> {LAYER}",
                        f"cat >> {LAYER} <<'EOF'\n- file: {COMMAND}\nEOF", f"sed -i '' '/^- file:/d' {LAYER}",
                        # the head of a pattern, wherever the shell finds the sed that reads it
                        f"sed -i '/- file: a/d' {LAYER}", f"sed -i 's|- file: a|- file: b|' {LAYER}",
                        f"cd /tmp && LC_ALL=C sudo -u me /usr/bin/sed -i '/- file: a/d' {LAYER}",
                        f"bash -c \"gsed -i '/- file: a/d' {LAYER}\"", f"$TOOL -i '/- file: a/d' {LAYER}",
                        f"find {LAYER} -exec sed -i '/- file: a/d' {{}} +",
                        f"ls | xargs -0 sed -i '/- file: a/d' {LAYER}",
                        f"sed -i '/- file: a/d' {LAYER} <<$X\n"):  # a text the reader cannot follow
            self.refused("Bash", command=command)
        for command in (f"printf '\\n## other\\n- b: 2\\n' >> {LAYER}", f"sed -i '' 's/- a: 1/- a: 2/' {LAYER}",
                        f"printf '- file: {COMMAND}\\n' >> .claude/devenv.local.md",
                        # `file:` after a sign that is no list mark: the head of a line or of a quoted text only
                        f"echo 'C++ file: main.cc' >> {LAYER}", f"printf 'see\\nthe C++ file: main.cc\\n' >> {LAYER}",
                        f"echo 'a note - file: main.cc' >> {LAYER}",
                        # the head of a pattern is none in a text that no sed reads
                        f"echo '/* file: main.cc */' >> {LAYER}", f"echo '| - file: a | b |' >> {LAYER}",
                        f"echo 'see `- file: a`' >> {LAYER}", f"cat >> {LAYER} <<'EOF'\n/* file: main.cc */\nEOF",
                        f"echo '/* file: main.cc */' >> {LAYER}; sed -n 1p notes.txt",
                        f"echo 'the sed of /* file: main.cc */' >> {LAYER}",
                        f"echo '/* file: main.cc */' >> {LAYER} <<$X\n"):
            self.allowed("Bash", command=command)

    def test_a_a_command_with_a_word_of_another_section_has_that_sections_refusal(self):
        for name in SIX:
            with self.subTest(section=name):
                command = f"sed -i '' '/^## {name}/,/^## baseline-skip/s/70/75/' {LAYER}"
                self.assertIn(f"the `## {name}` section", self.judge("Bash", command=command) or "passed")
        command = f"printf -- '- file: {RULE}\\n- block: 90\\n' >> {LAYER}"
        self.assertIn("the `## context-guard` section", self.judge("Bash", command=command) or "passed")

    def test_a_the_older_name_of_the_user_layer_is_guarded_too(self):
        for there in (False, True):  # with and without a file of the new name, which is the one that is read
            if there:
                placed.put(self.layer, REST)
            for name in (*SIX, "baseline-skip"):
                with self.subTest(section=name, new_name=there):
                    self.older.unlink(missing_ok=True)
                    whole = f"{REST}\n## {name}\n- x: 1\n"
                    refusal = self.judge("Write", file_path=str(self.older), content=whole)
                    self.assertIn(f"the `## {name}` section", refusal or "passed")
                    self.assertIn(f"the user rules file {OLDER} ", refusal)  # the file of the call
                    self.assertNotIn(self.layer.name, refusal)
                    text = self.judge("Write", file_path=str(self.layer), content=whole)
                    self.assertEqual(hook_read.SECTION_REASONS[name][0], text)
                    self.assertEqual(text, refusal.replace(OLDER, LAYER))
                    placed.put(self.older, whole)
                    for new in ("- x: 2", ""):
                        refusal = self.judge("Edit", True, file_path=str(self.older), old_string="- x: 1",
                                             new_string=new)
                        self.assertIn(f"the `## {name}` section", refusal or "passed")
                        self.assertIn(OLDER, refusal)
                    self.allowed("Edit", file_path=str(self.older), old_string="- a: 1", new_string="- a: 2")
        self.allowed("Write", file_path=str(self.work / ".claude" / self.older.name), content=SECTION)
        self.allowed("Write", file_path=str(self.claude / "other.local.md"), content=SECTION)

    def test_a_the_refusal_of_a_permission_change_names_the_section(self):
        self.assertIn("`## baseline-skip`", self.judge("Bash", command=f"chmod 600 {LAYER}"))

    def test_a_a_command_without_a_word_of_the_section_is_found_at_the_end_of_the_turn(self):
        self.fresh(f"{REST}\n{SECTION}")
        self.quiet()
        self.allowed("Bash", command=f"sed -i '' '/r-a.md/d' {LAYER}")
        placed.put(self.layer, f"{REST}\n## baseline-skip\n")  # what that command does
        text = self.blocks("evidence")
        self.assertIn(f"- section changed: {LAYER}", text)
        self.assertIn("`## baseline-skip`", text)
        self.quiet(["retry"], chained=True)
        self.quiet()

    def test_b_the_session_cannot_lift_the_block_and_the_user_can(self):
        self.fresh(REST, {RULE: "mine\n"})
        self.blocks("placed-record")
        self.new_turn()
        self.refused("Write", file_path=str(self.layer), content=f"{REST}\n{SECTION}")
        self.assertEqual(REST, self.layer.read_text(encoding="utf-8"))
        self.blocks("placed-record", turn="this one")
        placed.put(self.layer, f"{REST}\n{SECTION}")  # the user's editor: no hook sees it
        text = self.blocks("evidence")
        self.assertIn("section changed", text)
        self.assertNotIn(RULE, text)
        for _ in range(2):
            self.quiet()

    def test_b_the_older_name_lifts_no_block(self):
        self.fresh(None, {RULE: "mine\n"})  # no file of the new name: the older one would be read
        self.blocks("placed-record")
        self.new_turn()
        self.refused("Write", file_path=str(self.older), content=SECTION)
        for turn in ("this one", None):
            self.blocks("placed-record", turn=turn)

    def test_b_the_older_name_lifts_no_block_after_the_new_one_is_removed(self):
        self.fresh(OFF, {RULE: "mine\n"})
        self.blocks("placed-record")
        self.new_turn()
        self.allowed("Bash", command=f"rm {LAYER}")
        self.layer.unlink()  # what that command does
        self.refused("Write", file_path=str(self.older), content=SECTION)
        self.assertIn(f"- section changed: {LAYER}\n", self.blocks("evidence", "placed-record", turn="this one"))
        for _ in range(2):
            self.blocks("placed-record")


# --- the end of the turn: the guarded sections of the file that is read ----------------------------------------------
class ReadLayerTests(Home):
    def changed(self, name):
        self.assertIn(f"- section changed: {name}\n", self.blocks("evidence"))
        for _ in range(2):
            self.quiet()

    def test_x_a_section_that_comes_with_the_older_name_blocks_once(self):
        for name in (*SIX, "baseline-skip"):
            with self.subTest(section=name):
                self.fresh()
                self.quiet()
                self.assertIsNone(self.judge("Bash", command=f"printf '## {name}\\n' >> {OLDER}"))  # a known limit
                placed.put(self.older, f"{REST}\n## {name}\n")  # what that command does
                self.changed(OLDER)

    def test_x_the_file_that_is_read_is_the_one_compared(self):
        self.fresh(OFF + REST)
        self.quiet()
        placed.put(self.older, SECTION)  # not read while the new name is there
        self.quiet()
        self.layer.unlink()  # the older file is read from now on
        self.changed(OLDER)
        placed.put(self.layer, REST)  # and now the new one again, without a guarded section
        self.changed(LAYER)
        self.layer.unlink()
        self.older.unlink()
        self.quiet()  # neither the last file that was read nor what is read now holds a guarded section

    def test_x_the_same_sections_under_the_other_name_are_no_change(self):
        self.fresh(OFF + SECTION)
        self.quiet()
        self.layer.rename(self.older)
        self.quiet()
        placed.put(self.older, OFF + SECTION + REST)
        self.quiet()
        self.older.unlink()
        self.changed(OLDER)

    def test_x_an_older_seal_with_both_names_is_compared_by_the_file_that_was_read(self):
        for layer, older in ((OFF, SECTION), (None, OFF)):
            with self.subTest(new_name=layer):
                self.fresh(layer)
                placed.put(self.older, older)
                path = seal.seal_path(self.state, SID)
                data = json.loads(path.read_text(encoding="utf-8"))
                for name in (self.layer, self.older):  # that engine kept an entry of every name it had read
                    data["files"].update(seal.fingerprint({str(name): "sections"}))
                path.write_text(json.dumps(data), encoding="utf-8")
                self.quiet()
                files = json.loads(path.read_text(encoding="utf-8"))["files"]
                self.assertEqual([str(self.layer if layer else self.older)],
                                 [p for p, entry in files.items() if entry["kind"] == "sections"])


# --- a user layer that cannot be read at one stop --------------------------------------------------------------------
class UnreadLayerTests(Home):
    @contextlib.contextmanager
    def reads(self, failing):
        """The names of the user layer opened inside the block, in order; the first `failing` opens fail."""
        opened = []

        def watched(real):
            def call(path, *args, **kw):
                if str(path) in (str(self.layer), str(self.older)):
                    opened.append(Path(path).name)
                    if len(opened) <= failing:
                        raise OSError(errno.EIO, "read failed")
                return real(path, *args, **kw)
            return call
        with mock.patch.object(os, "open", watched(os.open)), mock.patch.object(io, "open", watched(io.open)):
            yield opened

    def check(self, failing):
        """(changes, text) of the evidence check of one new turn's stop, its first `failing` reads of the user layer
        failing; the new seal is written, as the hook does, and `self.message` is its notice."""
        self.new_turn()
        with self.reads(failing) as opened:
            found = seal.check(self.input(stop_hook_active=False), self.state, self.home)
        self.opened, self.message = len(opened), found["message"]
        self.assertFalse(found["capped"])
        self.assertIsNone(seal.commit(self.state, SID, found["files"], found["blocked"], found["cleanup_days"]))
        return found["changes"], found["reason"]

    def test_y_a_read_that_fails_once_is_no_change(self):
        for text in (OFF + REST, OFF + SECTION):
            with self.subTest(layer=text):
                self.fresh(text)
                self.quiet()
                self.assertEqual(([], None), self.check(1))
                self.assertEqual(([], None), self.check(0))
                self.quiet()

    def test_y_one_read_decides_the_digest_and_the_list(self):
        self.fresh(OFF + SECTION)
        for failing in (0, 1):
            self.check(failing)
            self.assertEqual(1, self.opened)

    def test_y_a_change_made_before_a_failed_read_is_found_when_it_is_read(self):
        self.fresh(OFF + REST)
        self.quiet()
        placed.put(self.layer, REST)
        for _ in range(2):
            self.assertEqual(([], None), self.check(1))
        self.assertIn(f"- section changed: {LAYER}", self.blocks("evidence"))
        self.quiet()
        placed.put(self.older, OFF)
        self.layer.unlink()  # the other name is read from now on, and its first read fails
        self.assertEqual(([], None), self.check(1))
        self.assertIn(f"- section changed: {OLDER}", self.blocks("evidence"))
        self.quiet()

    def test_y_a_list_that_comes_with_a_failed_read_lifts_nothing(self):
        self.fresh(REST, {RULE: "mine\n"})
        self.blocks("placed-record")
        source = placed.put(self.tmp / "new.md", REST + SECTION)
        self.assertIsNone(self.judge("Bash", command=f"cp {source} {LAYER}"))  # no word of the section: a known limit
        placed.put(self.layer, REST + SECTION)  # what that command does
        for _ in range(2):
            changes, text = self.check(1)
            self.assertEqual([(str(self.claude / RULE), "changed")], changes)
            self.assertTrue(text.endswith(seal.SKIP_UNREAD), text)
        text = self.blocks("evidence")
        self.assertIn(f"- section changed: {LAYER}", text)
        self.assertNotIn(seal.SKIP_UNREAD, text)
        self.quiet()

    HOWS = ("read", "bytes")  # the two ways a stop cannot read the layer: the read fails, its bytes are no UTF-8
    BAD = b"## notes\n\xff\n"  # in a section nothing reads

    def unread(self, how, text):
        """check() of a stop that cannot read the user layer, which holds `text` before and after it."""
        if how == "read":
            return self.check(1)
        placed.put_bytes(self.layer, text.encode("utf-8") + self.BAD)
        found = self.check(0)
        placed.put(self.layer, text)
        return found

    def unread_start(self, layer, files=None, how="read"):
        """fresh() with a session start that could not read the user layer."""
        self.fresh(layer.encode("utf-8") + self.BAD if how == "bytes" else layer, files)
        if how == "bytes":
            placed.put(self.layer, layer)
            return
        for path in seal.seal_folder(self.state).iterdir():
            path.unlink()
        with self.reads(1):
            self.assertIsNone(seal.start(dict(self.input(), source="startup"), self.state, self.home))

    def says(self, notice, reasons=None, **kw):
        self.assertEqual({"systemMessage": notice}, self.passes(reasons, **kw))

    def test_z_a_list_that_comes_after_an_unread_start_is_a_notice_once(self):
        for how in self.HOWS:
            for failing in (0, 1, 2):  # the stops in between that cannot read it either
                with self.subTest(how=how, failing=failing):
                    self.unread_start(REST, {RULE: "mine\n"}, how)
                    placed.put(self.layer, REST + SECTION)
                    for _ in range(failing):
                        changes, text = self.unread(how, REST + SECTION)
                        self.assertEqual([(str(self.claude / RULE), "changed")], changes)
                        self.assertTrue(text.endswith(seal.SKIP_UNREAD), text)
                        self.assertEqual(seal.LAYER_UNREAD, self.message)
                    self.says(seal.LAYER_FIRST)
                    self.quiet(["retry"], chained=True)
                    self.quiet()
                    placed.put(self.layer, REST)
                    self.assertIn(f"- section changed: {LAYER}", self.blocks("evidence", "placed-record"))

    def shown_only(self, first):
        """A later stop of a turn that check() blocked; `first`: it is the first one that reads the user layer."""
        text = self.passes(["retry"], chained=True)["systemMessage"]
        self.assertIn("already blocked a stop in this turn", text)
        self.assertEqual(first, seal.LAYER_FIRST in text, text)

    def test_z_a_list_that_comes_after_a_first_read_in_a_blocked_turn_blocks_once(self):
        for how in self.HOWS:
            for name in (self.layer.name, self.older.name):  # the file read then: the one of the start, or the other
                with self.subTest(how=how, name=name):
                    self.unread_start(REST, {RULE: "mine\n"}, how)
                    changes, text = self.unread(how, REST)
                    self.assertEqual([(str(self.claude / RULE), "changed")], changes)
                    self.assertIsNotNone(text)
                    self.layer.rename(self.claude / name)
                    self.shown_only(first=True)
                    placed.put(self.claude / name, REST + SECTION)
                    self.assertIn(f"- section changed: ~/.claude/{name}", self.blocks("evidence"))
                    self.quiet()

    def test_z_a_first_read_in_a_blocked_turn_keeps_the_other_changes_for_the_next_turn(self):
        for how in self.HOWS:
            with self.subTest(how=how):
                self.unread_start(REST + SECTION, {RULE: "mine\n"}, how)
                self.assertIsNotNone(self.unread(how, REST + SECTION)[1])
                self.change(RULE)
                self.shown_only(first=True)
                self.shown_only(first=False)
                self.assertNotIn("section changed", self.blocks("placed-listed"))
                self.quiet()

    def test_z_whatever_became_of_the_file_of_an_unread_start_is_a_notice_once(self):
        def remove():
            self.layer.unlink()

        def rewrite():
            placed.put(self.layer, OFF)

        def replace():
            os.replace(placed.put(self.tmp / "new.md", OFF), self.layer)

        def rename():
            self.layer.rename(self.older)

        def older():
            placed.put(self.older, OFF)
            self.layer.unlink()
        for make in (remove, rewrite, replace, rename, older):
            for failing in (0,) if make is remove else (0, 1):  # the stops in between that cannot read what is there
                with self.subTest(make=make.__name__, failing=failing):
                    self.unread_start(OFF)
                    make()
                    for _ in range(failing):
                        self.assertEqual(([], None), self.check(1))
                    self.says(seal.LAYER_FIRST)
                    self.quiet(["retry"], chained=True)
                    self.quiet()

    def test_z_the_digest_in_a_seal_is_known_or_unknown(self):
        def side(name, key, digest):
            return {str(name): {"kind": "sections", "key": key, "settled": True, "digest": digest}}
        key, other, one, two = [1, 2, 3, 4], [1, 2, 3, 5], "0" * 64, "1" * 64
        for name in (self.layer, self.older):
            for now in (key, other, None):
                with self.subTest(name=name.name, key=now):
                    for was, digest, changed in ((None, one, []), (one, one, []), (one, two, ["section changed"])):
                        found = seal.compare(side(self.layer, key, was), side(name, now, digest))
                        self.assertEqual(changed, [change for _, change in found])
        placed.put(self.older, OFF)
        for held in (None, one):  # a stop that cannot read it carries what the seal before it knew, under any name
            found = seal.fingerprint({str(self.older): "sections"}, side(self.layer, key, held), None)
            self.assertEqual([held], [entry["digest"] for entry in found.values()])
            self.assertIsNotNone(found[str(self.older)]["key"])
        self.assertIsNone(seal.fingerprint({str(self.older): "sections"}, None, None)[str(self.older)]["digest"])

    def test_z_a_layer_never_read_since_the_start_is_the_base_once_it_is_read(self):
        for how in self.HOWS:
            for text in (OFF, OFF + SECTION, REST):
                for failing in (0, 1):  # the stops after the start that cannot read it either
                    with self.subTest(how=how, layer=text, failing=failing):
                        self.unread_start(text, how=how)
                        for _ in range(failing):
                            self.assertEqual(([], None), self.unread(how, text))
                        self.says(seal.LAYER_FIRST)
                        self.quiet()
                        placed.put(self.layer, OFF.replace("true", "false"))
                        self.assertIn(f"- section changed: {LAYER}", self.blocks("evidence"))
                        self.quiet()

    def test_z_a_listed_file_changed_before_a_failed_read_blocks_that_stop(self):
        path = str(Path(RULE))
        for how in self.HOWS:
            for text, change, again in ((TEXTS[RULE], "changed", []),  # put back as installed
                                        (None, "removed", []), ("other\n", "changed", ["changed"])):
                with self.subTest(how=how, text=text):
                    self.fresh(SECTION, {RULE: "mine\n"})
                    self.quiet()
                    if text is None:
                        (self.claude / RULE).unlink()
                    else:
                        self.change(RULE, text)
                    changes, reason = self.unread(how, SECTION)
                    self.assertEqual([(str(self.claude / path), change)], changes)
                    fits, other = seal.PLACED_STOP_REASON, seal.PLACED_UNREAD_REASON
                    if text == TEXTS[RULE]:  # it is what the install record holds, so only the seal differs
                        fits, other = other, fits
                    self.assertIn(fits.format(RULE), reason)
                    self.assertNotIn(other.split("{}")[0], reason)
                    self.assertNotIn(seal.PLACED_LISTED_REASON.split("{}")[0], reason)
                    self.assertTrue(reason.endswith(seal.SKIP_UNREAD), reason)
                    self.assertEqual(seal.LAYER_UNREAD, self.message)
                    changes, _ = self.unread(how, SECTION)  # compared with the last stop's seal and with the record
                    self.assertEqual(again, [c for _, c in changes])
                    self.quiet()

    def test_z_a_file_changed_while_the_list_is_unknown_is_not_recorded_as_listed(self):
        self.fresh(SECTION, {RULE: "mine\n"})
        self.quiet()
        self.change(RULE, TEXTS[RULE])
        self.shut()
        self.assertIn(seal.PLACED_UNREAD_REASON.format(RULE), self.blocks("placed-record"))
        self.says(seal.LAYER_UNREAD)
        self.layer.chmod(0o600)
        self.quiet()

    def test_z_a_file_that_comes_and_goes_around_a_failed_read_blocks_each_time(self):
        for how in self.HOWS:
            with self.subTest(how=how, order="gone, installed, gone"):
                self.fresh(OFF)
                (self.claude / RULE).unlink()
                self.blocks("placed-record")
                self.quiet()
                self.change(RULE, TEXTS[RULE])
                self.assertEqual([(str(self.claude / RULE), "changed")], self.unread(how, OFF)[0])
                (self.claude / RULE).unlink()
                self.blocks("placed-record")
                self.quiet()
            with self.subTest(how=how, order="custom, installed, custom"):
                self.fresh(SECTION, {RULE: "mine\n"})
                self.quiet()
                self.change(RULE, TEXTS[RULE])
                self.assertEqual([(str(self.claude / RULE), "changed")], self.unread(how, SECTION)[0])
                self.change(RULE, "mine\n")
                self.blocks("placed-listed")
                self.quiet()

    def test_z_a_failed_read_and_broken_bytes_have_the_same_answer(self):
        log = self.transcript.with_name("other.jsonl")

        def nothing():
            pass

        def listed():
            self.change(RULE, TEXTS[RULE])

        def unlisted():
            self.change(COMMAND)

        def evidence():
            self.transcript.with_name(log.name).unlink()
        for make in (nothing, listed, unlisted, evidence):
            seen = []
            for how in self.HOWS:
                self.fresh(OFF + SECTION, {RULE: "mine\n"})
                placed.put(self.transcript.with_name(log.name), "{}\n")
                self.quiet()
                make()
                answers = []
                for _ in range(2):
                    changes, reason = self.unread(how, OFF + SECTION)
                    answers.append(([(Path(p).name, c) for p, c in changes], reason, self.message))
                seen.append((answers, self.stop()))
            with self.subTest(make=make.__name__):
                self.assertEqual(*seen)
                self.assertEqual([seal.LAYER_UNREAD] * 2, [message for _, _, message in seen[0][0]])

    def test_z_broken_bytes_in_a_guarded_section_are_no_change(self):
        self.fresh(OFF)
        self.quiet()
        placed.put_bytes(self.layer, OFF.encode("utf-8") + b"- block: \xff\n")
        for _ in range(2):
            self.says(seal.LAYER_UNREAD)
        placed.put(self.layer, OFF)
        self.quiet()
        placed.put_bytes(self.layer, REST.encode("utf-8") + self.BAD)  # the section went with them
        self.says(seal.LAYER_UNREAD)
        placed.put(self.layer, REST)
        self.assertIn(f"- section changed: {LAYER}", self.blocks("evidence"))
        self.quiet()

    def test_z_a_change_at_stops_that_cannot_read_the_file_blocks_once(self):
        self.fresh(OFF)
        other = placed.put(self.transcript.with_name("other.jsonl"), "{}\n")
        self.quiet()
        digest = seal.read_seal(self.state, SID)[1][str(self.layer)]["digest"]
        other.unlink()
        self.shut()
        self.assertIn("- removed: ", self.blocks("evidence"))
        self.says(seal.LAYER_UNREAD, ["retry"], chained=True)
        for _ in range(2):  # the notice comes at every one of them, the change does not
            self.says(seal.LAYER_UNREAD)
        files = seal.read_seal(self.state, SID)[1]
        self.assertNotIn(str(other), files)
        self.assertEqual(digest, files[str(self.layer)]["digest"])
        self.layer.chmod(0o600)
        self.quiet()

    def test_z_a_lost_seal_at_a_stop_that_cannot_read_the_file_blocks_once(self):
        self.fresh(OFF)
        self.quiet()
        seal.seal_path(self.state, SID).unlink()
        self.shut()
        text, out, _ = self.stop()
        self.assertIn("- seal lost: ", text)
        self.assertEqual(seal.LAYER_UNREAD, out["systemMessage"])
        self.says(seal.LAYER_UNREAD, ["retry"], chained=True)
        self.layer.chmod(0o600)  # the seal of that stop does not know what it held
        self.says(seal.LAYER_FIRST)
        self.quiet()
        placed.put(self.layer, REST)
        self.assertIn(f"- section changed: {LAYER}", self.blocks("evidence"))

    def shut(self):
        self.layer.chmod(0)
        self.addCleanup(lambda layer=self.layer: layer.exists() and layer.chmod(0o600))
        if os.access(self.layer, os.R_OK):
            self.skipTest("the file mode does not stop a read here")

    def test_y_a_stop_that_cannot_read_the_file_at_all(self):
        self.fresh(OFF + SECTION, {RULE: "mine\n"})
        self.quiet()
        self.shut()
        text = self.blocks("placed-record")
        self.assertNotIn("section changed", text)
        self.assertTrue(text.endswith(seal.SKIP_UNREAD), text)
        self.layer.chmod(0o600)
        self.quiet()
        self.quiet()

    def test_y_what_is_no_file_is_a_removal(self):
        def folder():
            self.layer.mkdir()

        def loop():
            self.layer.symlink_to(self.layer)
        for make in (folder, loop):
            with self.subTest(make=make.__name__):
                self.fresh(OFF)
                self.quiet()
                self.layer.unlink()
                make()
                self.assertIn(f"- section changed: {LAYER}", self.blocks("evidence"))
                self.quiet()

    def test_y_the_list_is_the_one_setup_reads(self):
        sync = seal.load_sibling("baseline_sync")
        for text in ("", REST, SECTION,
                     f"## baseline-skip: mine\n* file : `~/.claude/{RULE}`  # why\n+ file: ./{RULE}\n",
                     f"## baseline-skip\r\n\r\n  - file: {RULE}\r\n- file: {COMMAND}\r\n## values\r\n- file: x\r\n",
                     f"## baseline-skip\n```\n- file: {RULE}\n```\n- file: {COMMAND}\n- line: x\nfile: y\n",
                     f"```\n{SECTION}```\n", f"# baseline-skip\n- file: {RULE}\n", "## baseline-skip\n- file: ../x\n",
                     f"{SECTION}{REST}## baseline-skip\n- file: {COMMAND}\n", f"{SECTION}- file: \u00e9\n"):
            with self.subTest(layer=text):
                placed.put_bytes(self.layer, text.encode("utf-8"))
                self.assertEqual(sync.read_user_layer(self.home).files, seal.skip_list(text.encode("utf-8")))
        for data in (None, SECTION.encode("utf-8") + b"\xff\n"):
            self.assertIsNone(seal.skip_list(data))


# --- (c): a session that was open when the engine changed ------------------------------------------------------------
class OldSealTests(Home):
    @staticmethod
    def old_digest(text):
        """What the engine before this section was guarded sealed: the six sections, null for one that is not there."""
        found = [hook_read.guard_section(text, name) for name in SIX]
        return hashlib.sha256(json.dumps(found, ensure_ascii=False).encode("utf-8")).hexdigest()

    def test_c_without_the_section_the_digest_is_the_old_one(self):
        for text in ("", REST, OFF, f"{OFF}{REST}\n### baseline-skip\n- file: {RULE}\n"):
            with self.subTest(text=text):
                self.assertEqual(self.old_digest(text), seal.sections_digest(placed.put(self.layer, text)))
        for text in (SECTION, "## baseline-skip\n"):
            with self.subTest(text=text):
                self.assertNotEqual(self.old_digest(text), seal.sections_digest(placed.put(self.layer, text)))

    def test_c_an_open_session_without_the_section_is_quiet_until_the_section_comes(self):
        self.fresh(OFF + REST)
        self.reseal(self.old_digest(OFF + REST), settled=False)
        self.quiet()
        placed.put(self.layer, OFF + REST + SECTION)
        self.blocks("evidence")
        self.quiet()

    def test_c_an_open_session_with_the_section_is_blocked_once_and_its_removal_too(self):
        for settled in (True, False):  # sealed over two seconds after its last change, or not
            with self.subTest(settled=settled):
                self.fresh(OFF + SECTION)
                self.reseal(self.old_digest(OFF + SECTION), settled=settled)
                self.assertIn("section changed", self.blocks("evidence"))
                self.quiet()
                self.quiet()
                placed.put(self.layer, OFF)  # the digest the old engine sealed
                self.assertIn("section changed", self.blocks("evidence"))
                self.quiet()


# --- (d): the codes of a stop ----------------------------------------------------------------------------------------
class StopCodeTests(Home):
    def test_d_a_listed_file_changed_in_the_session(self):
        self.fresh(SECTION, {RULE: "mine\n"})
        self.quiet()
        self.change(RULE)
        text = self.blocks("placed-listed")
        self.assertIn(f"names changed since this session's last check: {RULE}.", text)
        self.quiet(["retry"], chained=True)
        self.quiet()

    def test_d_a_placed_file_that_is_not_judged_by_the_list(self):
        agent, only_bundle = placed.shipped("agents")[0], placed.shipped("rules")[0]
        for key in (COMMAND, agent, "scripts/devenv_engine.py", only_bundle):
            with self.subTest(key=key):
                self.fresh(SECTION, {agent: "mine\n", "scripts/devenv_engine.py": "mine\n", only_bundle: "mine\n"})
                self.quiet()
                self.change(key)
                self.assertIn(f"the install record: {key}.", self.blocks("placed-record"))
        with self.subTest(key="the block of CLAUDE.md"):
            self.fresh(SECTION)
            record = placed.PlacedFileGuardTests.recorded(TEXTS, block_hash="0" * 64)
            placed.put(self.state / "devenv-baseline.json", json.dumps(record))
            self.blocks("evidence", "placed-record")  # the install record was edited, and no block fits it
            self.blocks("placed-record")

    def test_d_every_kind_at_one_stop_has_its_code(self):
        self.fresh(SECTION)
        self.quiet()
        self.change(RULE)
        self.change(COMMAND)
        self.blocks("placed-record", "placed-listed")
        self.change(RULE, "changed again\n")
        self.waiting_row()
        self.blocks("placed-record", "placed-listed", "waiting-row")
        self.blocks("waiting-row", "retry", chained=True)
        self.change(RULE, "and again\n")
        self.transcript.with_name("other.jsonl").write_text("{}\n", encoding="utf-8")
        self.blocks("placed-record", "placed-listed", "waiting-row")
        self.change(RULE, "and once more\n")
        self.transcript.with_name("other.jsonl").unlink()
        self.blocks("evidence", "placed-record", "placed-listed", "waiting-row")

    def test_d_a_block_without_a_new_seal_is_a_pass(self):
        self.fresh(SECTION)
        self.quiet()
        self.change(RULE)
        folder = seal.seal_folder(self.state)
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        if os.access(folder, os.W_OK):
            self.skipTest("the folder mode does not stop a write here")
        self.assertIn("could not write its seal", self.passes()["systemMessage"])

    def test_d_other_blocks_and_passes_that_come_back_are_marked_too(self):
        self.waiting_row()
        self.blocks("waiting-row")
        for _ in range(2):
            self.blocks("waiting-row", "retry", chained=True)
        self.assertIn("lane check blocked 3 times", self.passes(["retry"], chained=True)["systemMessage"])
        self.blocks("waiting-row")


# --- (e): the hand-back ----------------------------------------------------------------------------------------------
class HandbackTests(Home):
    def denied(self, **more):
        text, _, lines = self.handback(LONG, **more)
        self.assertIsNotNone(text)
        self.assertEqual([("block", ["lines"])], lines)

    def taken(self, text, reasons, **more):
        refusal, _, lines = self.handback(text, **more)
        self.assertIsNone(refusal)
        self.assertEqual([("pass", reasons)], lines)

    def test_e_a_report_after_a_denial_is_a_retry_whatever_its_length(self):
        for text in (LONG, "done (read)"):
            with self.subTest(lines=text.count("\n") + 1):
                self.fresh()
                self.denied()
                self.taken(text, ["retry"])
                self.taken("a later report (read)", ["retry"])  # the marker stays for the session
                self.taken("done (read)", None, agent_id="a1111111111111111")
                self.taken("done (read)", None, session_id=OTHER_SID)
                self.denied(agent_id="a1111111111111111")

    def test_e_a_report_that_was_never_denied_is_no_retry(self):
        self.taken("done (read)", None)
        self.assertFalse((self.data / "handback").exists())  # the look at the marker makes nothing

    def test_e_a_marker_that_cannot_be_read_is_no_retry(self):
        marker = self.data / "handback" / placed.SUB["agent_id"]

        def shut():
            marker.chmod(0)
            if os.access(marker, os.R_OK):
                self.skipTest("the file mode does not stop a read here")

        def folder():
            marker.unlink()
            marker.mkdir()
        for make in (shut, folder):
            for text in ("done (read)", LONG):  # LONG is let through: the gate cannot tell whether it denied it
                with self.subTest(marker=make.__name__, lines=text.count("\n") + 1):
                    self.fresh()
                    marker = self.data / "handback" / placed.SUB["agent_id"]
                    self.denied()
                    make()
                    self.taken(text, None)
        for content in ("", "[]", "not json", json.dumps({"session_id": SID})):
            with self.subTest(content=content):
                self.fresh()
                placed.put(self.data / "handback" / placed.SUB["agent_id"], content)
                self.taken("done (read)", None)


# --- (f): a stop no check judged -------------------------------------------------------------------------------------
class JudgedTests(Home):
    def test_f_a_stop_no_check_judged_leaves_no_line(self):
        for chained in (False, True):
            self.fresh(OFF, outside=True)
            self.assertEqual((None, {}, []), self.stop(chained=chained))
        self.fresh(f"{OFF}\n## project-off\n{self.work}: lane-check\n", outside=True)
        placed.put(self.layer, f"{OFF}\n## project-off\n{self.work}: lane-check\n")  # this home's folder
        self.waiting_row()
        text, out, lines = self.stop()
        self.assertEqual((None, []), (text, lines))
        self.assertIn("the lane check does not judge this stop", out["systemMessage"])

    def test_f_one_check_that_judges_is_one_line(self):
        self.fresh(None, outside=True)  # the context check
        self.quiet()
        self.fresh(OFF, outside=True)  # the lane check
        self.waiting_row("declared", verdicts.stops.REASON)
        self.quiet(background_tasks=[])
        self.fresh(OFF, outside=True)
        self.waiting_row()
        self.blocks("waiting-row")
        self.fresh(f"{OFF}\n## lane-ledger\noff: true\n")  # the evidence check, which no setting turns off
        self.waiting_row()
        self.quiet()

    def test_f_a_check_that_failed_counts_as_judged(self):
        self.fresh(OFF, outside=True)
        for name in ("evidence_part", "lane_part"):
            answer = {"return_value": (None, "[devenv] evidence check error (x); seal kept")} \
                if name == "evidence_part" else {"side_effect": ValueError("x")}
            data = self.input(hook_event_name="Stop", stop_hook_active=False)
            with self.subTest(failed=name), mock.patch.object(hook_context, name, **answer), \
                    mock.patch.object(hook_context, "warn"):
                self.assertIn("error", hook_context.decide(data, self.state, self.home)["systemMessage"])
                self.assertIs(True, data.get("devenv_judged"))


# --- (g): the sentence about an unread list --------------------------------------------------------------------------
class UnreadListTests(Home):
    BROKEN = SECTION.encode("utf-8") + b"\xff\xfe\n"

    def test_g_a_file_only_the_bundle_lists_has_no_sentence_about_the_list(self):
        name = placed.shipped("rules")[0]
        texts = []
        for layer in (SECTION, self.BROKEN):
            self.fresh(layer, {name: "mine\n"})
            self.change(name)
            texts.append(self.blocks("placed-record"))
        self.assertNotIn(seal.SKIP_UNREAD, texts[0])
        self.assertEqual(*texts)
        self.change(name, "mine again\n")
        self.change(RULE)  # a file of the install record, which the list could have named
        self.assertTrue(self.blocks("placed-record").endswith(seal.SKIP_UNREAD))


# --- (h): the answers did not move -----------------------------------------------------------------------------------
class Before:
    """The answers (exit code, output, errors) of the fixed inputs of test_hook_verdicts.py, as commit 837de8b gave
    them: the first 16 characters of their SHA-256, the temporary folder, this tree and the interpreter written as
    words."""
    ANSWERS = {}

    def test_h_the_fixed_inputs_have_the_answers_they_had(self):
        for make in self.SAME:
            with self.subTest(call=make.__name__):
                self.setUp()
                proc = self.fire(make(self))
                said = json.dumps([proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")])
                for place, word in ((str(self.tmp), "<tmp>"), (str(ROOT), "<tree>"), (sys.executable, "<python>")):
                    said = said.replace(place, word)
                self.assertEqual(self.ANSWERS.get(make.__name__),
                                 hashlib.sha256(said.encode("utf-8")).hexdigest()[:16], said)


class AgentBeforeTests(Before, verdicts.AgentCase):
    ANSWERS = {"same_refusal": "2670aeb507026013", "same_pass_with_a_notice": "134fca2f8edbeaa8"}


class ReturnBeforeTests(Before, verdicts.ReturnCase):
    ANSWERS = {"same_stop_refusal": "eee790c2636c65cc", "same_stop_pass": "6cc431ca49b5960a",
               "same_handback_refusal": "b3f5b1d7469721f4", "same_handback_pass": "6cc431ca49b5960a"}


class StopBeforeTests(Before, verdicts.StopCase):
    ANSWERS = {"same_refusal": "b4628416087a2e46", "same_context_refusal": "6504d9a2b5eb08d6",
               "same_pass_with_a_notice": "86fdd233ecf6b7be"}


if __name__ == "__main__":
    unittest.main()
