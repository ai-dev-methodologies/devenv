"""Tests for the placed files guard: scripts/hook_read.py refuses a Write, an Edit or a Bash command that changes a
file the baseline placed or ships under the claude folder, or the devenv block of its CLAUDE.md (counter `guard` 18),
and scripts/evidence_seal.py compares those files and the block with the install record at the end of the main
session's turn.

Calls are judged as text by decide (judged for a subagent) in this process and never run; the home, the claude
folder (the root, `<home>/.claude`) and the working folder are temporary folders, so the real home is never named.
Bundle names are read from baseline/files/, so no shipped name is written here.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "baseline" / "files"
SID = "00000000-0000-4000-8000-0000000000f7"
SUB = {"agent_id": "a0123456789abcdef", "agent_type": "general-purpose"}
KINDS = ("agents/tier-a.md", "rules/r-a.md", "commands/c-a.md", "scripts/s-a.py")  # recorded, not shipped
OWN = ("agents/tier-own.md", "rules/r-own.md", "commands/c-own.md", "scripts/s-own.py")  # neither
OUTSIDE = "# notes\nitem before\n"
BLOCK = "<!-- DEVENV:START version=1 -->\n## rules\n- item inside\n<!-- DEVENV:END -->\n"
INNER = ["## rules", "- item inside"]
TAIL = "tail line\n"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_placed_under_test", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
seal = load("evidence_seal")
sync = load("baseline_sync")


def shipped(folder):
    """The relative paths of the bundle's files in one folder."""
    return sorted(p.relative_to(BUNDLE).as_posix() for p in (BUNDLE / folder).iterdir() if p.is_file())


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def put_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


class PlacedFileGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.root = self.home / ".claude"
        self.work = self.tmp / "work"
        for d in (self.root, self.work):
            d.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        _, groups = sync.read_manifest(ROOT / "baseline")
        self.tier_group = groups[sorted(t for t in groups if t.startswith("agents/"))[0]]
        self.record({"consent": True, "groups": [], "files": {k: "0" * 64 for k in KINDS}})

    # --- the hook ------------------------------------------------------------------------------------------
    def record(self, data):
        """Writes the install record under the root; None removes it."""
        path = self.root / "state" / "devenv-baseline.json"
        if data is None:
            if path.is_file():
                path.unlink()
            return path
        return put(path, data if isinstance(data, str) else json.dumps(data))

    def judge(self, tool, subagent=False, **tool_input):
        """(decision, counter guard, reason) for one call."""
        data = {"session_id": SID, "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                "cwd": str(self.work)}
        if subagent:
            data.update(SUB)
        out, counters, _ = (hook_read.judged if subagent else hook_read.decide)(data, str(self.root))
        spec = (out or {}).get("hookSpecificOutput") or {}
        return (spec.get("permissionDecision") or "allow", (counters or {}).get("guard"),
                spec.get("permissionDecisionReason") or "")

    def refused(self, tool, guard, **tool_input):
        """Refused by `guard` in the main session and in a subagent; the reasons."""
        reasons = []
        for subagent in (False, True):
            with self.subTest(tool=tool, input=tool_input, subagent=subagent):
                decision, got, reason = self.judge(tool, subagent, **tool_input)
                self.assertEqual((decision, got), ("deny", guard))
                reasons.append(reason)
        return reasons

    def denied(self, tool, **tool_input):
        """Refused, by whichever guard answers, in the main session and in a subagent."""
        for subagent in (False, True):
            with self.subTest(tool=tool, input=tool_input, subagent=subagent):
                self.assertEqual(self.judge(tool, subagent, **tool_input)[0], "deny")

    def passes(self, tool, **tool_input):
        for subagent in (False, True):
            with self.subTest(allowed=tool, input=tool_input, subagent=subagent):
                self.assertEqual(self.judge(tool, subagent, **tool_input)[0], "allow")

    def write_and_edit(self, path, guard):
        self.refused("Write", guard, file_path=str(path), content="x")
        self.refused("Edit", guard, file_path=str(path), old_string="a", new_string="b")

    def bash_refused(self, command, guard):
        self.refused("Bash", guard, command=command)

    def bash_passes(self, command):
        self.passes("Bash", command=command)

    def claude_md(self, text):
        return put(self.root / "CLAUDE.md", text)

    def edit_md(self, old, new, **extra):
        return dict(file_path=str(self.root / "CLAUDE.md"), old_string=old, new_string=new, **extra)

    # --- the end of the turn -------------------------------------------------------------------------------
    def seal_home(self, name, record=None, files=None, raw=None, claude_md=None):
        """A home <tmp>/<name>/home with one session transcript: `files` {key: text} and `raw` {key: bytes} put
        under its .claude, `claude_md` as its CLAUDE.md, and `record` (None: no install record) as
        .claude/state/devenv-baseline.json. Returns (home, claude, state, data)."""
        home = self.tmp / name / "home"
        claude = home / ".claude"
        state = claude / "state"
        transcript = put(claude / "projects" / "-tmp-work" / f"{SID}.jsonl", '{"n": 0}\n')
        for key, text in (files or {}).items():
            put(claude / key, text)
        for key, data in (raw or {}).items():
            put_bytes(claude / key, data)
        if claude_md is not None:
            put(claude / "CLAUDE.md", claude_md)
        if record is not None:
            put(state / "devenv-baseline.json", json.dumps(record))
        return home, claude, state, {"session_id": SID, "transcript_path": str(transcript), "cwd": str(self.work)}

    def seal_and_stop(self, home, state, data, change=None):
        """Seals at a session start, runs `change` (when given), and returns the stop's check."""
        self.assertIsNone(seal.start(dict(data, hook_event_name="SessionStart", source="startup"), state, home))
        if change is not None:
            change()
        return seal.check(dict(data, hook_event_name="Stop"), state, home)

    @staticmethod
    def recorded(texts, **extra):
        return dict({"version": "1", "consent": True, "groups": [],
                     "files": {k: digest(t) for k, t in texts.items()}}, **extra)

    # --- 1 -------------------------------------------------------------------------------------------------
    def test_a_write_or_edit_of_a_recorded_file_is_refused_in_every_kind(self):
        agent = shipped("agents")[0]
        states = (("gate off", {"consent": True, "groups": []}),
                  ("gate on", {"consent": True, "groups": [self.tier_group]}),
                  ("other group", {"consent": True, "groups": ["no-such-group"]}),
                  ("consent false", {"consent": False, "groups": [self.tier_group]}),
                  ("no consent", {"groups": [self.tier_group]}))
        for label, state in states:
            self.record(dict(state, files={k: "0" * 64 for k in KINDS}))
            for key in KINDS + (agent,):
                guard = 5 if label == "gate on" and key == agent else 18
                with self.subTest(state=label, key=key):
                    self.write_and_edit(self.root / key, guard)
        self.record({"consent": True, "groups": [], "files": {k: "0" * 64 for k in KINDS}})
        for key in OWN:
            self.passes("Write", file_path=str(self.root / key), content="x")
            self.passes("Edit", file_path=str(self.root / key), old_string="a", new_string="b")
        self.passes("Write", file_path=str(self.root / "devenv.local.md"), content="x")
        self.passes("Read", file_path=str(self.root / KINDS[1]))
        self.passes("Write", file_path=str(self.work / "CLAUDE.md"), content="x")
        # hard links: a second name of a placed file is refused as guard 9, the CLAUDE.md block rule holds for its
        links = self.tmp / "links"
        links.mkdir()
        for key in KINDS:
            put(self.root / key, "placed\n")
            alias = links / key.replace("/", "-")
            os.link(self.root / key, alias)
            self.write_and_edit(alias, 9)
        self.claude_md(OUTSIDE + BLOCK + TAIL)
        md_alias = links / "claude-md"
        os.link(self.root / "CLAUDE.md", md_alias)
        self.passes("Write", file_path=str(md_alias), content="# other\n" + BLOCK + TAIL)
        self.passes("Edit", file_path=str(md_alias), old_string="item before", new_string="item after")
        self.refused("Write", 18, file_path=str(md_alias), content=OUTSIDE + BLOCK.replace("inside", "x") + TAIL)
        self.refused("Edit", 18, file_path=str(md_alias), old_string="- item inside", new_string="- item x")
        self.bash_refused(f"echo x > {md_alias}", 9)
        own = put(links / "r-own.md", "mine\n")
        self.passes("Write", file_path=str(own), content="x")
        self.passes("Write", file_path=str(self.root / OWN[1]), content="x")
        # a CLAUDE.md that is the same file as a lane ledger file: the guards that answered before still answer
        lanes = self.root / "state" / "lanes"
        lanes.mkdir(parents=True, exist_ok=True)
        md = self.root / "CLAUDE.md"
        for how in ("hard", "symbolic"):
            lane = put(lanes / f"proj-{how}.jsonl", "{}\n")
            md.unlink()
            (os.link if how == "hard" else os.symlink)(lane, md)
            with self.subTest(link=how):
                self.refused("Write", 6, file_path=str(lane), content="x")
                self.refused("Edit", 6, file_path=str(lane), old_string="{}", new_string="[]")
                guard = 9 if how == "hard" else 6  # a symbolic link's real path is the lane file: guard 6 answers first
                self.refused("Write", guard, file_path=str(md), content="{}\n")
                self.refused("Edit", guard, file_path=str(md), old_string="{}", new_string="[]")
        # a CLAUDE.md that is a symbolic link to a placed file (a recorded key, a name only the bundle lists): the
        # placed file guard still answers, by the file's own name and by the name CLAUDE.md
        (links / KINDS[1].replace("/", "-")).unlink()  # the hard link above would let guard 9 answer instead
        for key in (KINDS[1], shipped("commands")[0]):
            put(self.root / key, "placed\n")
            md.unlink()
            os.symlink(self.root / key, md)
            with self.subTest(placed_link=key):
                self.refused("Write", 18, file_path=str(self.root / key), content="x\n")
                self.refused("Edit", 18, file_path=str(self.root / key), old_string="placed", new_string="changed")
                self.denied("Write", file_path=str(md), content="x\n")
                self.denied("Edit", file_path=str(md), old_string="placed", new_string="changed")
        # the same for a target of each guard: a CLAUDE.md that is the same file as it never lets an unmarked Write
        # through (by the CLAUDE.md name for a hard link only where guard 9 counts the file; see the return)
        repo = self.tmp / "repo"
        for folder in ("objects", "refs/heads"):
            (repo / ".git" / folder).mkdir(parents=True)
        put(repo / ".git" / "HEAD", "ref: refs/heads/main\n")
        ledgers = repo / ".improve" / "state"
        put(self.root / "devenv.local.md", "# user\n")
        user_alias = links / "user-alias.md"
        os.link(self.root / "devenv.local.md", user_alias)
        targets = ((3, self.root / "projects" / "-p" / "s1.jsonl"), (6, lanes / "proj-sweep.jsonl"),
                   (12, self.root / "scripts" / "devenv_engine.py"), (13, self.root / "state" / "context-guard" / "s1.json"),
                   (8, self.root / "plugins" / "installed_plugins.json"), (4, ledgers / "review-exemptions.tsv"),
                   (10, ledgers / "review-rounds.tsv"), (14, ledgers / "dispatch-seal" / "x.json"),
                   (5, self.root / "state" / "devenv-baseline.json"), (9, user_alias), (18, self.root / KINDS[1]))
        for guard, target in targets:
            if not target.exists():
                put(target, "x\n")
        for how in ("symbolic", "hard"):
            for guard, target in targets:
                md.unlink()
                (os.symlink if how == "symbolic" else os.link)(target, md)
                with self.subTest(sweep=guard, link=how):
                    self.denied("Write", file_path=str(target), content="y\n")
                    if how == "symbolic" or guard in (6, 12, 8, 5, 9, 18):
                        self.denied("Write", file_path=str(md), content="y\n")

    # --- 2 -------------------------------------------------------------------------------------------------
    def test_a_bash_write_or_removal_of_a_recorded_file_is_refused_in_every_kind(self):
        forms = ("echo x > {}", "echo x >> {}", "rm {}", "mv {} /tmp/p", "cp /tmp/x {}", "sed -i.bak s/a/b/ {}",
                 "tee {}", "touch {}", "ln {} /tmp/p-alias", "ln -s {} /tmp/p-alias", "(rm {})", "timeout 5 rm {}",
                 "echo x ->{}")
        for key in KINDS:
            for spelling in (f"{self.root}/{key}", f"~/.claude/{key}"):
                for form in forms:
                    self.bash_refused(form.format(spelling), 18)
        for record in ({"consent": True, "groups": [], "files": {k: "0" * 64 for k in KINDS}}, None, "not json"):
            self.record(record)
            with self.subTest(record=record):
                self.bash_refused(f"rm -rf {self.root}/rules", 18)
                self.bash_refused(f"rm {self.root}/rules/*.md", 18)
                self.bash_refused("rm -rf ~/.claude/commands", 18)
                self.bash_refused("rm -rf ~/.claude/scripts", 12)
        self.record({"consent": True, "groups": [], "files": {k: "0" * 64 for k in KINDS}})
        p = f"{self.root}/{KINDS[1]}"
        for command in (f"cat {p}", f"grep -n a {p}", f"cp {p} /tmp/p", f"ls {self.root}/rules",
                        f"echo x > {self.root}/rules/r-own.md", "echo x > /tmp/o", f"rm {self.root}/rules/r-own.md"):
            self.bash_passes(command)
        long = "; ".join(["echo a"] * 1800)
        decision, guard, _ = self.judge("Bash", True, command=long)
        self.assertEqual(decision, "allow")
        self.assertNotEqual(guard, 17)
        decision, guard, reason = self.judge("Bash", True, command=long + f"; rm {p}")
        self.assertEqual(decision, "deny")
        self.assertNotIn("no decision within", reason)
        links = self.tmp / "links"
        links.mkdir()
        for key in KINDS:
            put(self.root / key, "placed\n")
            alias = links / key.replace("/", "-")
            os.link(self.root / key, alias)
            self.bash_refused(f"echo x > {alias}", 9)
            self.bash_refused(f"rm {alias}", 9)

    # --- 3 -------------------------------------------------------------------------------------------------
    def test_the_protected_set_comes_from_the_install_record_and_closes_without_it(self):
        only_shipped = shipped("rules")[0]
        self.record({"consent": True, "groups": [], "files": {k: "0" * 64 for k in KINDS}})
        for key in KINDS + (only_shipped,):
            self.write_and_edit(self.root / key, 18)
        for key in OWN:
            self.passes("Write", file_path=str(self.root / key), content="x")
        self.passes("Write", file_path=str(self.root / "devenv.local.md"), content="x")
        one_each = [shipped(f)[0] for f in ("agents", "rules", "commands")] + \
            [k for k in shipped("scripts") if not k.endswith("/devenv_engine.py")][:1]
        records = (("none", None, False), ("not json", "{not json", True), ("not an object", "[1, 2]", True),
                   ("no files", {"consent": True}, False), ("empty files", {"files": {}}, False),
                   ("a folder", "folder", True))
        for label, record, gate in records:
            folder = self.root / "state" / "devenv-baseline.json"
            self.record(None)
            if folder.is_dir():
                folder.rmdir()
            if record == "folder":
                folder.mkdir(parents=True)
            else:
                self.record(record)
            with self.subTest(record=label):
                for key in one_each:
                    self.refused("Write", 5 if gate and key.startswith("agents/") else 18,
                                 file_path=str(self.root / key), content="x")
                self.bash_refused(f"rm {self.root}/{one_each[1]}", 18)
                for key in OWN:
                    self.passes("Write", file_path=str(self.root / key), content="x")
                self.passes("Write", file_path=str(self.root / "devenv.local.md"), content="x")
        folder = self.root / "state" / "devenv-baseline.json"
        if folder.is_dir():
            folder.rmdir()
        outside = self.tmp / "abs.md"
        self.record({"files": {"../outside.md": "0" * 64, str(outside): "0" * 64, "": "0" * 64,
                               "rules\\r-b.md": "0" * 64, KINDS[1]: "0" * 64}})
        self.write_and_edit(self.root / KINDS[1], 18)
        self.write_and_edit(self.root / "rules" / "r-b.md", 18)
        for path in (self.home / "outside.md", outside, self.root / "devenv.local.md"):
            self.passes("Write", file_path=str(path), content="x")
            self.passes("Edit", file_path=str(path), old_string="a", new_string="b")

    # --- 4 -------------------------------------------------------------------------------------------------
    def test_the_claude_md_block_is_refused_and_text_outside_it_is_free(self):
        md = str(self.root / "CLAUDE.md")
        self.claude_md(OUTSIDE + BLOCK + TAIL)
        self.passes("Edit", **self.edit_md("item before", "item changed"))
        self.passes("Edit", **self.edit_md("tail line", "last line"))
        self.refused("Edit", 18, **self.edit_md("- item inside", "- item edited"))
        self.refused("Edit", 18, **self.edit_md("before\n<!-- DEVENV:START version=1 -->",
                                                "before\n<!-- DEVENV:START version=2 -->"))
        self.refused("Edit", 18, **self.edit_md("", "x"))
        self.refused("Edit", 18, **self.edit_md("<!-- DEVENV:START version=1 -->\n## rules",
                                                "<!-- DEVENV:START version=1 -->\n## rules too"))
        self.refused("Edit", 18, **self.edit_md("tail line", "tail line <!-- DEVENV:END -->"))
        self.refused("Edit", 18, **self.edit_md("item before\n<!-- DEVENV:START", "item before<!-- DEVENV:START"))
        self.refused("Edit", 18, **self.edit_md("<!-- DEVENV:END -->\ntail", "<!-- DEVENV:END -->tail"))
        self.refused("Edit", 18, **self.edit_md("item", "thing", replace_all=True))
        self.passes("Write", file_path=md, content="# other notes\n" + BLOCK + "another tail\n")
        self.refused("Write", 18, file_path=md, content=OUTSIDE + BLOCK.replace("item inside", "item other") + TAIL)
        self.refused("Write", 18, file_path=md, content=OUTSIDE + TAIL)
        self.refused("Write", 18, file_path=md, content=OUTSIDE + BLOCK + TAIL + "<!-- DEVENV:START version=1 -->\n")
        self.refused("Edit", 18, **self.edit_md(None, "x"))
        self.refused("Write", 18, file_path=md, content=None)
        # a character that ends a line for str.splitlines but not for the install sync (only a line feed does)
        start_line = BLOCK.split(chr(10))[0]
        for code in (13, 11, 12, 28, 29, 30, 133, 8232, 8233):
            sep = chr(code)
            with self.subTest(separator=code):
                self.refused("Edit", 18, **self.edit_md("item before" + chr(10), "item before" + chr(10) + "foo" + sep))
                self.refused("Write", 18, file_path=md, content=OUTSIDE + "foo" + sep + BLOCK + TAIL)
                self.refused("Edit", 18, **self.edit_md(start_line, start_line + sep + "foo"))
                self.refused("Edit", 18, **self.edit_md("<!-- DEVENV:END -->", "<!-- DEVENV:END -->" + sep + "foo"))
        # an old_string the file does not hold word for word is refused (the tool may match it another way)
        self.refused("Edit", 18, **self.edit_md("no such text", "x"))
        self.refused("Edit", 18, **self.edit_md("don" + chr(8217) + "t forget", "x"))
        # an empty new_string: the tool also takes the line feed after the place, so a line next to a mark joins it
        self.refused("Edit", 18, **self.edit_md("before", ""))  # the line before the start mark
        self.refused("Edit", 18, **self.edit_md("inside", ""))  # the block's last line, before the end mark
        self.refused("Edit", 18, **self.edit_md("END -->", ""))  # the end mark line itself
        self.passes("Edit", **self.edit_md("notes", ""))  # a line away from the block
        self.passes("Edit", **self.edit_md("line", ""))
        (self.root / "CLAUDE.md").unlink()
        self.passes("Write", file_path=md, content="# notes without marks\n")
        self.claude_md("# only notes\n")
        self.passes("Write", file_path=md, content="# other notes\n")
        self.refused("Write", 18, file_path=md, content="# notes\n" + BLOCK)
        for command in (f"echo x >> {md}", "rm ~/.claude/CLAUDE.md", f"sed -i.bak s/a/b/ {md}"):
            self.bash_refused(command, 18)
        for command in (f"cat {md}", "grep a ~/.claude/CLAUDE.md", f"echo x > {self.work}/CLAUDE.md"):
            self.bash_passes(command)
        # a CLAUDE.md that cannot be read is refused
        (self.root / "CLAUDE.md").unlink()
        put_bytes(self.root / "CLAUDE.md", b"\xff\xfe" + BLOCK.encode("utf-8"))
        self.refused("Write", 18, file_path=md, content="x")
        self.refused("Edit", 18, **self.edit_md("a", "b"))
        (self.root / "CLAUDE.md").unlink()
        (self.root / "CLAUDE.md").mkdir()
        self.refused("Write", 18, file_path=md, content="x")
        self.refused("Edit", 18, **self.edit_md("a", "b"))
        (self.root / "CLAUDE.md").rmdir()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "CLAUDE.md")
            self.refused("Write", 18, file_path=md, content="x")
            self.refused("Edit", 18, **self.edit_md("a", "b"))

    # --- 5 -------------------------------------------------------------------------------------------------
    def test_the_setup_command_lines_pass_while_the_guard_is_on(self):
        self.bash_refused(f"rm {self.root}/{KINDS[1]}", 18)
        text = (ROOT / "skills" / "setup" / "SKILL.md").read_text(encoding="utf-8")
        found = re.findall(r"`(devenv-py [^`]*baseline_sync\.py[^`]*)`", text)
        self.assertGreaterEqual(len(found), 7)
        plugin = f"{self.root}/plugins/cache/devenv/devenv/1.0.0"
        for raw in found:
            command = raw
            for mark, value in (("${CLAUDE_PLUGIN_ROOT}", plugin), ("${user_config.python}", "/usr/bin/python3"),
                                ("<names>", "delegation"), ("<titles>", "Operating rules"), ("<ids>", "a1"),
                                ("<target>", KINDS[1]), ("N:HASH", "3:abc")):
                command = command.replace(mark, value)
            command = re.sub(r"\[([^\[\]|]*)\|[^\[\]]*\]", r"\1", command)
            command = re.sub(r"\s+", " ", command.replace("[", "").replace("]", "").replace("...", "")).strip()
            self.assertNotIn("<", command)
            self.assertNotIn("$", command)
            self.bash_passes(command)

    # --- 6 -------------------------------------------------------------------------------------------------
    def test_an_error_in_reading_the_set_refuses_a_call_that_names_the_user_folder(self):
        self.record(None)
        lanes = self.root / "state" / "lanes" / "proj-0123abcd.jsonl"
        with mock.patch.object(hook_read, "SCRIPTS_DIR", self.tmp / "no-bundle" / "scripts"), \
                contextlib.redirect_stderr(io.StringIO()):
            for reason in self.refused("Write", 3, file_path=str(self.root / KINDS[1]), content="x"):
                self.assertTrue(reason.startswith(hook_read.JUDGEMENT_REASON))
            self.bash_passes("echo x")
            self.refused("Write", 6, file_path=str(lanes), content="x")
            self.bash_refused(f"echo x > {lanes}", 6)

    # --- 7 -------------------------------------------------------------------------------------------------
    def test_a_placed_file_or_the_block_changed_in_any_way_blocks_the_end_of_the_turn(self):
        texts = {k: f"placed {k}\n" for k in KINDS}
        block_hash = sync.inner_hash(INNER)
        for key in KINDS:
            for how in ("append", "replace"):
                home, claude, state, data = self.seal_home(f"a-{key.split('/')[0]}-{how}",
                                                           self.recorded(texts), texts)
                target = claude / key

                def change():
                    if how == "append":
                        with open(target, "a", encoding="utf-8", newline="\n") as f:
                            f.write("more\n")
                    else:
                        put(target.with_name("swap"), "swapped\n")
                        os.replace(target.with_name("swap"), target)
                self.assertNotIn("agent_id", data)  # a subagent's change is a file change too: no caller is named
                result = self.seal_and_stop(home, state, data, change)
                with self.subTest(key=key, how=how):
                    self.assertIsNotNone(result["reason"])
                    self.assertIn((str(target), "changed"), result["changes"])
                    self.assertIn(key, result["reason"])
        # the block of CLAUDE.md
        home, claude, state, data = self.seal_home("block", self.recorded(texts, block_hash=block_hash), texts,
                                                   claude_md=OUTSIDE + BLOCK + TAIL)
        result = self.seal_and_stop(home, state, data, lambda: put(
            claude / "CLAUDE.md", OUTSIDE + BLOCK.replace("item inside", "item edited") + TAIL))
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / "CLAUDE.md"), "changed"), result["changes"])
        self.assertIn("/devenv:setup", result["reason"])
        # a name only the bundle lists: changed after the seal, or made after it
        name = shipped("rules")[0]
        original = (BUNDLE / name).read_bytes()
        home, claude, state, data = self.seal_home("shipped-changed", self.recorded(texts), texts, {name: original})
        result = self.seal_and_stop(home, state, data, lambda: put(claude / name, "edited\n"))
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / name), "changed"), result["changes"])
        home, claude, state, data = self.seal_home("shipped-new", self.recorded(texts), texts)
        result = self.seal_and_stop(home, state, data, lambda: put(claude / name, "made by a session\n"))
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / name), "changed"), result["changes"])
        # a difference already there at the seal, for a recorded file and for the block
        home, claude, state, data = self.seal_home("before-seal", self.recorded(texts),
                                                   dict(texts, **{KINDS[1]: "changed before the seal\n"}))
        result = self.seal_and_stop(home, state, data)
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / KINDS[1]), "changed"), result["changes"])
        home, claude, state, data = self.seal_home("block-before-seal", self.recorded(texts, block_hash=block_hash),
                                                   texts, claude_md=OUTSIDE + BLOCK.replace("inside", "x") + TAIL)
        result = self.seal_and_stop(home, state, data)
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / "CLAUDE.md"), "changed"), result["changes"])
        # a change in a turn whose stop was skipped: the next stop still blocks
        home, claude, state, data = self.seal_home("skipped", self.recorded(texts), texts)
        first = self.seal_and_stop(home, state, data)
        self.assertIsNone(first["reason"])
        self.assertIsNone(seal.commit(state, first["session"], first["files"], first["blocked"],
                                      first["cleanup_days"]))
        put(claude / KINDS[2], "changed in a skipped turn\n")
        put(claude / KINDS[2], "changed again\n")
        result = seal.check(dict(data, hook_event_name="Stop"), state, home)
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / KINDS[2]), "changed"), result["changes"])

    # --- 8 -------------------------------------------------------------------------------------------------
    def test_the_end_of_the_turn_passes_for_what_setup_wrote_what_the_user_removed_and_text_outside_the_block(self):
        texts = {k: f"placed {k}\n" for k in KINDS}
        block_hash = sync.inner_hash(INNER)
        home, claude, state, data = self.seal_home("on", self.recorded(texts), texts)
        result = self.seal_and_stop(home, state, data, lambda: put(claude / KINDS[1], "not what was recorded\n"))
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / KINDS[1]), "changed"), result["changes"])
        # what setup wrote: the file and its record hash together, the block and its block_hash together
        home, claude, state, data = self.seal_home("setup", self.recorded(texts, block_hash=block_hash), texts,
                                                   claude_md=OUTSIDE + BLOCK + TAIL)

        def setup_writes():
            new = dict(texts, **{k: f"new {k}\n" for k in KINDS[1:]})
            for key in KINDS[1:]:
                put(claude / key, new[key])
            put(claude / "CLAUDE.md", OUTSIDE + BLOCK.replace("item inside", "item new") + TAIL)
            put(state / "devenv-baseline.json", json.dumps(self.recorded(
                new, block_hash=sync.inner_hash(["## rules", "- item new"]))))
        result = self.seal_and_stop(home, state, data, setup_writes)
        changed = {p for p, _ in result["changes"]}
        for key in KINDS[1:]:
            self.assertNotIn(str(claude / key), changed)
        self.assertNotIn(str(claude / "CLAUDE.md"), changed)
        # the entry script and a shipped agent definition without a record: removed or put back to the bundle's own
        # text, they block as before
        agent = shipped("agents")[0]
        engine = "scripts/devenv_engine.py"
        home, claude, state, data = self.seal_home("no-record", None, {agent: "mine\n", engine: "mine\n"})

        def back_to_bundle():
            (claude / agent).unlink()
            put_bytes(claude / engine, (BUNDLE / engine).read_bytes())
        result = self.seal_and_stop(home, state, data, back_to_bundle)
        self.assertIsNotNone(result["reason"])
        self.assertIn((str(claude / agent), "removed"), result["changes"])
        self.assertIn((str(claude / engine), "changed"), result["changes"])
        # a block with no block_hash in the record, left as it is
        home, claude, state, data = self.seal_home("no-hash", self.recorded(texts), texts,
                                                   claude_md=OUTSIDE + BLOCK + TAIL)
        result = self.seal_and_stop(home, state, data)
        self.assertEqual((result["changes"], result["reason"]), ([], None))
        # no block_hash in the record: a CLAUDE.md that cannot be read or whose marks are broken is not compared
        for label, data in (("not utf-8", b"\xff\xfe" + BLOCK.encode("utf-8")),
                            ("start mark only", (OUTSIDE + BLOCK.split(chr(10))[0] + chr(10)).encode("utf-8"))):
            for record in (self.recorded(texts), None):
                home, claude, state, data_in = self.seal_home(f"no-hash-{label[:3]}-{record is None}", record, texts)
                put_bytes(claude / "CLAUDE.md", data)
                result = self.seal_and_stop(home, state, data_in)
                with self.subTest(claude_md=label, record=record is not None):
                    self.assertEqual((result["changes"], result["reason"]), ([], None))
        # a recorded file the user removed before the seal, and a shipped name removed after it
        name = shipped("rules")[0]
        kept = {k: t for k, t in texts.items() if k != KINDS[3]}
        home, claude, state, data = self.seal_home("removed", self.recorded(texts), kept,
                                                   {name: (BUNDLE / name).read_bytes()})
        result = self.seal_and_stop(home, state, data, lambda: (claude / name).unlink())
        self.assertEqual((result["changes"], result["reason"]), ([], None))
        # a line outside the block changed, and nothing changed
        home, claude, state, data = self.seal_home("outside", self.recorded(texts, block_hash=block_hash), texts,
                                                   claude_md=OUTSIDE + BLOCK + TAIL)
        result = self.seal_and_stop(home, state, data, lambda: put(claude / "CLAUDE.md",
                                                                   "# changed notes\n" + BLOCK + TAIL))
        self.assertEqual((result["changes"], result["reason"]), ([], None))
        home, claude, state, data = self.seal_home("nothing", self.recorded(texts, block_hash=block_hash), texts,
                                                   claude_md=OUTSIDE + BLOCK + TAIL)
        result = self.seal_and_stop(home, state, data)
        self.assertEqual((result["changes"], result["reason"]), ([], None))
        # a shipped name that differed from the bundle before the seal and is left as it is
        home, claude, state, data = self.seal_home("shipped-before", self.recorded(texts), texts,
                                                   {name: b"the user's own text\n"})
        result = self.seal_and_stop(home, state, data)
        self.assertEqual((result["changes"], result["reason"]), ([], None))


if __name__ == "__main__":
    unittest.main()
