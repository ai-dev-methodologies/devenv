"""Tests for the premise check of question files: rules_layer.rule_cites and read_cite, the citations the order check
reads into the seal (`dispatch_check.py order`) and the question file check of the closing check (`close`).

The closing cases build the sandbox of tests/test_dispatch_check.py (CloseCase: a git repository with an ignored
improve layer, a linked worktree `../wt` on branch `feat/x`) and write orders from tests/fixtures/premise/order-card.md:
its write list holds the question file `<name>-question.md` of the area folder, and its task line cites
`rules/sample-rules.md:4`. setUp writes tests/fixtures/premise/rules-sample.md to `rules/sample-rules.md` of the sandbox
repository and commits it (the linked worktree is made before, so it does not hold the file). A case with sub-cases
makes another sandbox of the same kind for each (fresh): a passing close writes the closed marker, and a seal is
written once. Every text here is made up for the tests.
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_check as base  # noqa: E402  the sandbox helpers; its test classes are not imported

ROOT = Path(__file__).resolve().parent.parent
PREMISE = ROOT / "tests" / "fixtures" / "premise"
RULES = "rules/sample-rules.md"
CITE = "rules/sample-rules.md:4"
CITE5 = "rules/sample-rules.md:5"
LINE4 = ("- Keep recorded benchmark runs and their raw logs. Never rewrite or discard them unless a reviewer "
         "signs off.")
LINE5 = "- Caches may be regenerated at any time."
RULE, KEEP, ACT = "규칙 문장:", "지키는 유형:", "동작 유형:"
TYPES = f"{KEEP} Benchmark record\n{ACT} Cache file\n"
TASK = f"1. 물음 파일에 `{CITE}`의 줄 전체와 두 유형을 싣는다."
QUESTION_ITEM = " · `.improve/engine/NAME-question.md`"
WHOLE = "is not the whole line read at the seal"
# Characters that end a line for str.splitlines but not for a split at line feeds, written as code points only.
LB_CHARS = [chr(c) for c in (0x0D, 0x0B, 0x0C, 0x1C, 0x1D, 0x1E, 0x85, 0x2028, 0x2029)]
LB_REASON = "the line holds a character that ends a line in a question file"
NOT_READ = "was not read at the seal; cite it in the order and reseal"
# The reasons read_cite gives for a linked rules file, and the closing refusal for a cite of the order the seal did not
# read because the order already held as many cites as one seal reads.
LEAVES_REPO = ("the path leaves the repository because the file or a folder above it links to a place outside it, so "
               "keep the file and its folders as plain ones inside the repository")
LEAVES_CLAUDE = ("the path leaves ~/.claude because the file or a folder above it links to a place outside that folder, "
                 "so keep the file and its folders as plain ones inside it, or cite the file it links to by its path "
                 "in the repository when that is a rules file there")
PAST_END = "the line is past the end of the file"
AT_LIMIT = ("was not read at the seal (a seal reads at most 100 citations of an order); leave this cite out of the "
            "question file")
AMENDED = ("--judged", "C8", "--order-amended")
NL = chr(10)  # a line feed


def load_rules():
    spec = importlib.util.spec_from_file_location("rules_layer_premise_test", ROOT / "scripts" / "rules_layer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fixture(name):
    return (PREMISE / name).read_text(encoding="utf-8")


def rule_line(text, cite=CITE):
    return f"{RULE} `{cite}` 「{text}」\n"


def card(*lines):
    return "# Question: which way should the step go?\n\n" + "".join(lines)


def unread(why):
    """The closing refusal for a cite the seal holds without its line, with the reason `why` it was not read."""
    return f"was not read at the seal ({why}); fix that cause and reseal, or leave this cite out of the question file"


class QuestionCase(base.CloseCase):
    def setUp(self):
        super().setUp()
        rules = self.top / RULES
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text(fixture("rules-sample.md"), encoding="utf-8")
        base.git(self.top, "add", "rules")
        self.commit(self.top, "rules")

    def text(self, name="demo"):
        return fixture("order-card.md").replace("NAME", name)

    def variant(self, name="demo", cite=None, question=True, rules_item=False):
        """The order card with another cite on its task line, without the question file item, or with the rules
        file as a write list item of the engine repository."""
        text = fixture("order-card.md")
        self.assertIn(TASK, text)
        self.assertIn(QUESTION_ITEM, text)
        if cite is not None:
            text = text.replace(TASK, TASK.replace(CITE, cite))
        if not question:
            text = text.replace(QUESTION_ITEM, "")
        if rules_item:
            text = text.replace(QUESTION_ITEM, QUESTION_ITEM + f" · `{RULES}`")
        return text.replace("NAME", name)

    def fresh(self):
        """Another sandbox of the same kind."""
        other = type(self)(self._testMethodName)
        other.setUp()
        self.addCleanup(other.doCleanups)
        return other

    def ask(self, text, name="demo"):
        path = self.area / f"{name}-question.md"
        path.write_text(text, encoding="utf-8")
        return path

    def asked(self, question, name="demo", text=None):
        """An order dispatched, worked and reviewed, with its question file: ready to close."""
        path = self.dispatch(name, text)
        self.work(name)
        self.review(name)
        if question is not None:
            self.ask(question, name)
        return path

    def seal_path(self, name="demo"):
        return self.top / ".improve" / "state" / "dispatch-seal" / f"{name}.json"

    def seal_data(self, name="demo"):
        return json.loads(self.seal_path(name).read_text(encoding="utf-8"))

    def drop_premise(self, name="demo", first_only=False):
        """The seal as the version before this check writes it: no `premise` in its entries."""
        data = self.seal_data(name)
        for entry in data["entries"][:1] if first_only else data["entries"]:
            entry.pop("premise", None)
        self.seal_path(name).write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                        encoding="utf-8")

    def rules_file(self, text):
        (self.top / RULES).write_text(text, encoding="utf-8")

    def commit_rules(self, lines):
        """The rules file holds `lines` as written (no newline translation) and is committed before the order."""
        (self.top / RULES).write_text("".join(lines), encoding="utf-8", newline="")
        self.commit(self.top, "rules changed")

    def layer(self, text):
        path = self.top / ".claude" / "devenv.local.md"
        path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")

    def amend(self, path, lines):
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n" + lines)

    def reseal(self, path, name="demo", reason="fix pass"):
        proc = self.run_check("order", "--reseal", reason, str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        (self.area / f"{name}-return.md").write_text(base.RETURN, encoding="utf-8")  # newer than the reseal
        return proc.stdout

    @staticmethod
    def question_lines(out):
        return [ln for ln in out.splitlines() if ln.startswith("close: question: ")]


class CiteReadingTests(unittest.TestCase):
    """rules_layer.rule_cites and read_cite: which `path:line` texts are rules file lines, and what a line holds."""

    def setUp(self):
        self.rl = load_rules()

    def cites(self, text, extra=()):
        return [(c["cite"], c["kind"]) for c in self.rl.rule_cites(text, extra)]

    def test_rule_cites_reads_the_default_list_outside_fences(self):
        text = ("본문 rules/a.md:3 · CLAUDE.md:12 · docs/x.md:4 · sub/rules/b.md:9 · rules/a.md:12-14 · rules/a.md:0 · "
                "docs/handbook.md:4 · rules/a.md:3.\n"
                "```\nrules/fenced.md:5\n```\n~~~\nrules/fenced.md:5\n~~~\n")
        with self.subTest("the default list, first seen order, once each"):
            self.assertEqual([{"cite": "rules/a.md:3", "path": "rules/a.md", "line": 3, "kind": "rule"},
                              {"cite": "CLAUDE.md:12", "path": "CLAUDE.md", "line": 12, "kind": "rule"},
                              {"cite": "sub/rules/b.md:9", "path": "sub/rules/b.md", "line": 9, "kind": "rule"},
                              {"cite": "rules/a.md:12", "path": "rules/a.md", "line": 12, "kind": "rule"}],
                             self.rl.rule_cites(text))
        with self.subTest("a glob of the premise section adds a file"):
            self.assertEqual([("rules/a.md:3", "rule"), ("CLAUDE.md:12", "rule"), ("sub/rules/b.md:9", "rule"),
                              ("rules/a.md:12", "rule"), ("docs/handbook.md:4", "rule")],
                             self.cites(text, ("docs/handbook.md",)))
        with self.subTest("a particle right after the number"):
            self.assertEqual([("rules/a.md:3", "rule"), ("CLAUDE.md:12", "rule"), ("rules/b.md:5", "rule")],
                             self.cites("rules/a.md:3의 둘째 문장, CLAUDE.md:12에서, `rules/b.md:5`의"))
        with self.subTest("hangul right before the path"):
            self.assertEqual([("rules/a.md:3", "rule"), ("CLAUDE.md:10", "rule")],
                             self.cites("규칙rules/a.md:3과 루트CLAUDE.md:10"))

    def test_rule_cites_marks_user_layer_paths_by_the_closed_list(self):
        text = ("~/.claude/rules/n.md:2 ~/.claude/CLAUDE.md:1 ~/.claude/rules/sub/n.md:2 ~/other/rules/n.md:2 "
                "/abs/rules/n.md:2 ../up/rules/n.md:2 ~/.claude/notes.md:2")
        self.assertEqual([("~/.claude/rules/n.md:2", "user"), ("~/.claude/CLAUDE.md:1", "user"),
                          ("~/.claude/rules/sub/n.md:2", "outside"), ("~/other/rules/n.md:2", "outside"),
                          ("/abs/rules/n.md:2", "outside"), ("../up/rules/n.md:2", "outside")], self.cites(text))

    def test_read_cite_gives_the_line_or_a_reason(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        top, home = root / "proj", root / "home"
        (top / "rules").mkdir(parents=True)
        (home / ".claude" / "rules").mkdir(parents=True)
        (top / "rules" / "a.md").write_text("first line\n\n  - third line  \n", encoding="utf-8")
        (home / ".claude" / "rules" / "u.md").write_text("user line\n", encoding="utf-8")
        (top / "rules" / "dir.md").mkdir()
        (top / "rules" / "bad.md").write_bytes(b"\xff\xfe\n")
        (root / "outside.md").write_text("outside line\n", encoding="utf-8")
        os.symlink(root / "outside.md", top / "rules" / "link.md")
        (top / "rules" / "crlf.md").write_bytes(b"one\r\ntwo\r\n")
        (top / "rules" / "long.md").write_text("x" * 4001 + "\n", encoding="utf-8")

        def read(cite):
            found = self.rl.rule_cites(cite)
            self.assertEqual([cite], [c["cite"] for c in found])
            return self.rl.read_cite(top, home, found[0])

        for cite, line in (("rules/a.md:1", "first line"), ("rules/a.md:3", "- third line"),
                           ("~/.claude/rules/u.md:1", "user line"), ("rules/crlf.md:2", "two")):
            with self.subTest(cite=cite):
                self.assertEqual(({"line": line}, None), read(cite))
        for cite, why in (("rules/a.md:2", "the line is empty"),
                          ("rules/a.md:9", "the line is past the end of the file"),
                          ("rules/none.md:1", "the file is missing"), ("rules/dir.md:1", "the file cannot be read"),
                          ("rules/bad.md:1", "the file cannot be read"),
                          ("rules/link.md:1", LEAVES_REPO),
                          ("rules/long.md:1", "the line is longer than 4000 characters"),
                          ("/abs/rules/n.md:2", "the path is outside the closed list")):
            with self.subTest(cite=cite):
                self.assertEqual((None, why), read(cite))
        with self.subTest("r1"):
            (top / "rules" / "lb.md").write_text("".join(f"- first part{ch}second part\n" for ch in LB_CHARS),
                                                 encoding="utf-8", newline="")
            (top / "rules" / "edge.md").write_text("".join(f"{ch}- edge line{ch}\n" for ch in LB_CHARS),
                                                   encoding="utf-8", newline="")
            for n, ch in enumerate(LB_CHARS, 1):
                self.assertEqual((None, LB_REASON), read(f"rules/lb.md:{n}"), hex(ord(ch)))
                self.assertEqual(({"line": "- edge line"}, None), read(f"rules/edge.md:{n}"), hex(ord(ch)))
            self.assertEqual(({"line": "one"}, None), read("rules/crlf.md:1"))
        with self.subTest("r4"):
            (top / "rules" / "big.md").write_bytes(b"- big line\n" + b"x" * (2 * 1024 * 1024 + 1 - 11))
            self.assertEqual(2 * 1024 * 1024 + 1, (top / "rules" / "big.md").stat().st_size)
            self.assertEqual((None, "the file is larger than 2097152 bytes"), read("rules/big.md:1"))
        with self.subTest("r6"):
            os.symlink(root / "outside.md", home / ".claude" / "rules" / "link.md")
            self.assertEqual((None, LEAVES_CLAUDE), read("~/.claude/rules/link.md:1"))

    def repository(self):
        """A temporary repository folder with an empty rules folder, and a reader of its cites."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve() / "proj"
        (top / "rules").mkdir(parents=True)

        def read(cite):
            found = self.rl.rule_cites(cite)
            self.assertEqual([cite], [c["cite"] for c in found])
            return self.rl.read_cite(top, Path(tmp.name).resolve() / "home", found[0])

        return top, read

    def test_read_cite_reads_a_file_exactly_at_the_size_bound(self):
        top, read = self.repository()
        (top / "rules" / "big.md").write_bytes(f"- big line{NL}".encode("ascii") + b"x" * (2 * 1024 * 1024 - 11))
        self.assertEqual(2 * 1024 * 1024, (top / "rules" / "big.md").stat().st_size)
        self.assertEqual(({"line": "- big line"}, None), read("rules/big.md:1"))

    def test_read_cite_drops_a_byte_order_mark_at_the_start_of_a_file(self):
        top, read = self.repository()
        mark = chr(0xFEFF)
        (top / "rules" / "bom.md").write_text(f"{mark}- first line{NL}second line{NL}third{mark}part{NL}",
                                              encoding="utf-8")
        (top / "rules" / "only.md").write_text(f"{mark}{NL}second line{NL}", encoding="utf-8")
        for name in ("bom.md", "only.md"):
            self.assertEqual(bytes([0xEF, 0xBB, 0xBF]), (top / "rules" / name).read_bytes()[:3])
        for cite, line in (("rules/bom.md:1", "- first line"), ("rules/bom.md:2", "second line"),
                           ("rules/only.md:2", "second line")):
            with self.subTest(cite=cite):
                self.assertEqual(({"line": line}, None), read(cite))
        with self.subTest("a first line that holds only the mark"):
            self.assertEqual((None, "the line is empty"), read("rules/only.md:1"))
        with self.subTest("the mark in the middle of a line stays"):
            self.assertEqual(({"line": f"third{mark}part"}, None), read("rules/bom.md:3"))
        with self.subTest("mark, then three spaces before a line of 3998 characters"):
            (top / "rules" / "spaced.md").write_text(mark + "   " + "x" * 3998, encoding="utf-8")
            self.assertEqual(({"line": "x" * 3998}, None), read("rules/spaced.md:1"))
        with self.subTest("mark, then a form feed before the line"):
            (top / "rules" / "form.md").write_text(mark + chr(0x0C) + "abc", encoding="utf-8")
            self.assertEqual(({"line": "abc"}, None), read("rules/form.md:1"))
        with self.subTest("mark alone, without a line break"):
            (top / "rules" / "bare.md").write_bytes(bytes([0xEF, 0xBB, 0xBF]))
            self.assertEqual((None, PAST_END), read("rules/bare.md:1"))
        with self.subTest("mark twice, the second stays"):
            (top / "rules" / "two.md").write_text(mark + mark + "abc", encoding="utf-8")
            self.assertEqual(({"line": mark + "abc"}, None), read("rules/two.md:1"))


class OriginalCaseTests(QuestionCase):
    def test_original_case_card_changes_the_verdict(self):
        partial, full = fixture("card-partial.md"), fixture("card-full.md")
        whole = f"close: question: .improve/engine/demo-question.md: the text shown for {CITE} {WHOLE}"
        types = f"needs a {KEEP} line and a {ACT} line (what the rule line protects, what the action touches)"
        with self.subTest("A: the partial card fails, and the dry run prints the same lines"):
            box = self.fresh()
            path = box.asked(partial)
            self.assertEqual(CITE, box.seal_data()["entries"][0]["premise"]["cites"][0]["cite"])
            out = box.refuses(path, whole, types)
            self.assertEqual(2, len(box.question_lines(out)), out)
            dry = box.close(path, "--dry-run", "--judged", "C8")
            self.assertEqual(6, dry.returncode, dry.stdout + dry.stderr)
            self.assertEqual(box.question_lines(out), box.question_lines(dry.stdout))
        with self.subTest("C: the whole line passes under the new check"):
            box = self.fresh()
            box.closes(box.asked(full), "--judged", "C8")
        with self.subTest("B: a seal without premise, the version before, passes the partial card"):
            box = self.fresh()
            path = box.asked(partial)
            box.drop_premise()
            self.assertEqual([], box.question_lines(box.closes(path, "--judged", "C8")))
        with self.subTest("D: the card sealed whole and made partial after the seal"):
            box = self.fresh()
            box.ask(full)
            path = box.asked(partial)
            out = box.refuses(path, whole)
            self.assertNotIn("demo-question.md changed after dispatch", out)


class QuestionLineTests(QuestionCase):
    def test_question_needs_whole_rule_line(self):
        for label, shown, passes in (
                ("i the second sentence", "Never rewrite or discard them unless a reviewer signs off.", False),
                ("ii the first sentence", "Keep recorded benchmark runs and their raw logs.", False),
                ("iii one word changed", LINE4.replace("recorded", "unrecorded"), False),
                ("iv spaces around the whole line", f"  {LINE4}  ", True),
                ("v the list marker left out", LINE4[2:], False)):
            with self.subTest(label):
                box = self.fresh()
                path = box.asked(card(rule_line(shown), TYPES))
                if passes:
                    box.closes(path, "--judged", "C8")
                else:
                    box.refuses(path, f"the text shown for {CITE} {WHOLE}")
        with self.subTest("vi the cite in the text without a rules line"):
            box = self.fresh()
            path = box.asked(card(f"The step is {CITE} today.\n", TYPES))
            box.refuses(path, f"{CITE} has no {RULE} line that shows it")
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        marks = "- Keep runs 「a」 and 「b」. Never rewrite them."
        with self.subTest("q7"):
            for shown, passes in ((marks, True), (marks[:marks.index("」")], False)):
                box = self.fresh()
                box.commit_rules(lines[:3] + [marks + "\n"] + lines[4:])
                path = box.asked(card(rule_line(shown), TYPES))
                if passes:
                    box.closes(path, "--judged", "C8")
                else:
                    box.refuses(path, f"the text shown for {CITE} {WHOLE}")
        with self.subTest("q8"):
            ticks = "- Keep runs in the `log` dir (see `x`). Never rewrite them."
            box = self.fresh()
            box.commit_rules(lines[:3] + [ticks + "\n"] + lines[4:])
            box.closes(box.asked(card(rule_line(ticks), TYPES)), "--judged", "C8")

    def test_question_needs_both_targets(self):
        needs = f"needs a {KEEP} line and a {ACT} line"
        for label, lines, passes in (
                ("i no keep line", (f"{ACT} Cache file\n",), False),
                ("ii no act line", (f"{KEEP} Benchmark record\n",), False),
                ("iii an empty keep value", (f"{KEEP} \n", f"{ACT} Cache file\n"), False),
                ("iv both lines inside a code fence", ("```\n", TYPES, "```\n"), False),
                ("v both lines", (TYPES,), True)):
            with self.subTest(label):
                box = self.fresh()
                path = box.asked(card(rule_line(LINE4), *lines))
                if passes:
                    box.closes(path, "--judged", "C8")
                else:
                    box.refuses(path, needs)

    def test_plain_wording_card_is_judged_by_its_cite_not_its_wording(self):
        plain = fixture("card-plain-wording.md")
        with self.subTest("no conflict word, a cite without its line"):
            box = self.fresh()
            box.refuses(box.asked(plain), f"{CITE} has no {RULE} line that shows it")
        with self.subTest("the same card with the whole line and both types"):
            box = self.fresh()
            box.closes(box.asked(plain + rule_line(LINE4) + TYPES), "--judged", "C8")


class SealInputTests(QuestionCase):
    def test_cite_not_read_at_the_seal_is_refused(self):
        with self.subTest("a and b: a cite only the question holds, then the order cites it and is resealed"):
            box = self.fresh()
            path = box.asked(card(rule_line(LINE5, CITE5), TYPES))
            box.refuses(path, f"{CITE5} {NOT_READ}")
            box.amend(path, f"- 물음 파일이 `{CITE5}`도 인용한다.\n")
            box.reseal(path)
            self.assertEqual(LINE5, {c["cite"]: c["line"] for c in
                                     box.seal_data()["entries"][-1]["premise"]["cites"]}[CITE5])
            box.closes(path, "--judged", "C8", "--order-amended")
        with self.subTest("c: a question file the widening lines add"):
            box = self.fresh()
            path = box.asked(fixture("card-partial.md"), text=box.variant(question=False))
            box.amend(path, "- 쓰기 목록 확대: `.improve/engine/demo-question.md`\n")
            box.refuses(path, f"close: question: .improve/engine/demo-question.md: the text shown for {CITE} {WHOLE}",
                        flags=("--judged", "C8", "--order-amended"))
        beyond = "rules/sample-rules.md:99"

        def widened_and_resealed(question):
            """A seal that took `beyond` quietly (no question file), then a widening line adds the question file and
            a reseal follows: the reseal passes, and the question file is written after it."""
            box = self.fresh()
            text = box.variant(question=False).replace(TASK, TASK + f"\n2. 끝 너머 `{beyond}`도 본다.")
            path = box.asked(None, text=text)
            held = box.seal_data()["entries"][0]["premise"]["cites"]
            self.assertEqual([None], [c["line"] for c in held if c["cite"] == beyond])
            box.amend(path, "- 쓰기 목록 확대: `.improve/engine/demo-question.md`\n")
            box.reseal(path)
            entries = box.seal_data()["entries"]
            self.assertEqual(LINE4, {c["cite"]: c["line"] for c in entries[1]["premise"]["cites"]}[CITE])
            self.assertEqual(entries[0]["premise"]["cites"][0], entries[1]["premise"]["cites"][0])
            box.ask(question)
            return box, path

        with self.subTest("s1"):
            box, path = widened_and_resealed(fixture("card-full.md"))
            box.closes(path, "--judged", "C8", "--order-amended")
        with self.subTest("s2"):
            box, path = widened_and_resealed(fixture("card-full.md") + rule_line("x", beyond))
            box.refuses(path, f"close: question: .improve/engine/demo-question.md: {beyond} {unread(PAST_END)}",
                        flags=("--judged", "C8", "--order-amended"))

    def test_close_refusal_for_a_cite_the_seal_could_not_read_gives_its_reason_and_a_way_on(self):
        name = ".improve/engine/demo-question.md"
        beyond = f"{RULES}:99"
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        many = [f"{RULES}:{n}" for n in (1, 3, 4, 5, 6)] + [f"{RULES}:{n}" for n in range(7, 103)]
        self.assertEqual(101, len(set(many)))

        def cited(cites):
            return "".join(f"- `{c}`{NL}" for c in cites)

        def sealed_then_asked(text, question, rules=None):
            """The seal is taken without the question file (with its item from the start the order check refuses a
            cite it cannot read), a widening line adds the question file, a reseal follows, and the question file is
            written after it."""
            box = self.fresh()
            if rules is not None:
                box.commit_rules(rules)
            path = box.asked(None, text=text)
            box.amend(path, f"- 쓰기 목록 확대: `.improve/engine/demo-question.md`{NL}")
            box.reseal(path)
            box.ask(question)
            return box, path

        past = self.variant(question=False).replace(TASK, TASK + f"{NL}2. 끝 너머 `{beyond}`도 본다.")
        past_card = fixture("card-full.md") + rule_line("x", beyond)
        with self.subTest("a a cite past the end of the file, then d the cause fixed and a reseal"):
            box, path = sealed_then_asked(past, past_card)
            box.refuses(path, f"close: question: {name}: {beyond} {unread(PAST_END)}", flags=AMENDED)
            box.rules_file("".join(lines + [f"- Added line {n}.{NL}" for n in range(7, 100)]))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(f"- 쓰기 목록 확대: `{RULES}`{NL}")
            box.reseal(path)
            self.assertEqual("- Added line 99.", {c["cite"]: c["line"] for c in
                                                  box.seal_data()["entries"][-1]["premise"]["cites"]}[beyond])
            box.ask(fixture("card-full.md") + rule_line("- Added line 99.", beyond))
            self.assertEqual([], box.question_lines(box.closes(path, *AMENDED)))
        with self.subTest("b a line that holds a line separator"):
            rules = lines[:3] + [f"- Keep recorded runs.{chr(0x2028)}Never rewrite them.{NL}"] + lines[4:]
            box, path = sealed_then_asked(self.variant(question=False), card(rule_line("- Keep recorded runs."), TYPES),
                                          rules)
            self.assertEqual([LB_REASON], [c.get("reason") for c in box.seal_data()["entries"][-1]["premise"]["cites"]])
            box.refuses(path, f"close: question: {name}: {CITE} {unread(LB_REASON)}", flags=AMENDED)
        with self.subTest("c an order that cites as many lines as one seal reads, a card that cites one more"):
            box = self.fresh()
            box.commit_rules(lines + [f"- Many line {n}.{NL}" for n in range(1, 101)])
            path = box.asked(card(rule_line("- Many line 96.", many[-1]), TYPES),
                             text=box.variant().replace(TASK, cited(many[:-1])))
            self.assertEqual(100, len(box.seal_data()["entries"][0]["premise"]["cites"]))
            out = box.refuses(path, f"close: question: {name}: {many[-1]} {AT_LIMIT}")
            self.assertNotIn("cite it in the order and reseal", out)
        with self.subTest("e a reason edited by hand into two lines is written on one"):
            box, path = sealed_then_asked(past, past_card)
            data = box.seal_data()
            for entry in data["entries"]:
                for held in entry["premise"]["cites"]:
                    if held["cite"] == beyond:
                        held["reason"] = f"first part{NL}second part"
            box.seal_path().write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + NL,
                                       encoding="utf-8")
            whole = f"close: question: {name}: {beyond} {unread('first part' + chr(92) + 'nsecond part')}"
            self.assertIn(whole, box.refuses(path, whole, flags=AMENDED).splitlines())
        with self.subTest("f the cite past the limit, held with its reason"):
            box, path = sealed_then_asked(self.variant(question=False).replace(TASK, cited(many)),
                                          card(rule_line("- Many line 96.", many[-1]), TYPES),
                                          lines + [f"- Many line {n}.{NL}" for n in range(1, 101)])
            held = box.seal_data()["entries"][-1]["premise"]["cites"]
            self.assertEqual(101, len(held))
            self.assertEqual([many[-1]], [c["cite"] for c in held if c["line"] is None])
            out = box.refuses(path, f"close: question: {name}: {many[-1]} {AT_LIMIT}", flags=AMENDED)
            self.assertNotIn("fix that cause", out)
        with self.subTest("g a cite held with its reason in an order that holds as many cites as one seal reads"):
            far = f"{RULES}:500"
            box, path = sealed_then_asked(self.variant(question=False).replace(TASK, cited(many[:99] + [far])),
                                          card(rule_line("x", far), TYPES),
                                          lines + [f"- Many line {n}.{NL}" for n in range(1, 101)])
            held = box.seal_data()["entries"][-1]["premise"]["cites"]
            self.assertEqual(100, len(held))
            self.assertEqual({far: PAST_END}, {c["cite"]: c.get("reason") for c in held if c["line"] is None})
            out = box.refuses(path, f"close: question: {name}: {far} {unread(PAST_END)}", flags=AMENDED)
            self.assertNotIn("a seal reads at most", out)
        with self.subTest("h an order that holds 99 cites, a card that cites two more"):
            box = self.fresh()
            box.commit_rules(lines + [f"- Many line {n}.{NL}" for n in range(1, 101)])
            path = box.asked(card(rule_line("- Many line 95.", many[99]), rule_line("- Many line 96.", many[100]),
                                  TYPES), text=box.variant().replace(TASK, cited(many[:99])))
            self.assertEqual(99, len(box.seal_data()["entries"][0]["premise"]["cites"]))
            out = box.refuses(path, f"close: question: {name}: {many[99]} {NOT_READ}",
                              f"close: question: {name}: {many[100]} {AT_LIMIT}")
            self.assertEqual([], [ln for ln in out.splitlines()
                                  if many[100] in ln and "cite it in the order and reseal" in ln])

        def reason_edited(reason):
            """The seal of `past` with the reason held for `beyond` edited by hand, written with ASCII escapes."""
            box, path = sealed_then_asked(past, past_card)
            data = box.seal_data()
            for entry in data["entries"]:
                for held in entry["premise"]["cites"]:
                    if held["cite"] == beyond:
                        held["reason"] = reason
            box.seal_path().write_text(json.dumps(data, indent=1, sort_keys=True) + NL, encoding="utf-8")
            return box, path

        with self.subTest("i a reason edited by hand to hold an unpaired surrogate is written escaped"):
            box, path = reason_edited("cause " + chr(0xD800))
            self.assertIn("cause " + chr(92) + "ud800", box.seal_path().read_text(encoding="utf-8"))
            box.refuses(path, f"close: question: {name}: {beyond} {unread('cause ' + chr(92) + 'ud800')}",
                        flags=AMENDED)
        with self.subTest("j a reason edited by hand into a number"):
            box, path = reason_edited(7)
            box.refuses(path, f"close: question: {name}: {beyond} {NOT_READ}", flags=AMENDED)

    def test_card_for_a_rules_file_with_a_byte_order_mark_closes(self):
        first = f"{RULES}:1"
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        self.assertEqual("# Sample rules", lines[0].strip())
        for label, shown, passes in (("a the visible line whole", "# Sample rules", True),
                                     ("a a letter left out", "# Sample rule", False),
                                     ("b the mark carried in the card", chr(0xFEFF) + "# Sample rules", False)):
            with self.subTest(label):
                box = self.fresh()
                box.commit_rules([chr(0xFEFF) + lines[0]] + lines[1:])
                self.assertEqual(bytes([0xEF, 0xBB, 0xBF]), (box.top / RULES).read_bytes()[:3])
                path = box.asked(card(rule_line(shown, first), TYPES), text=box.variant(cite=first))
                self.assertEqual([{"cite": first, "kind": "rule", "line": "# Sample rules"}],
                                 box.seal_data()["entries"][0]["premise"]["cites"])
                note = "(the text shown holds a byte order mark, the line read at the seal does not)"
                if passes:
                    box.closes(path, "--judged", "C8")
                else:
                    out = box.refuses(path, f"the text shown for {first} {WHOLE}")
                    if label.startswith("b "):
                        self.assertIn(f"the text shown for {first} {WHOLE} {note}", out)
                    else:
                        self.assertNotIn(note, out)

    def test_order_refusal_for_a_linked_rules_file_says_how_to_go_on(self):
        for label, cite, why in (("a a user layer rules file", "~/.claude/rules/link.md:1", LEAVES_CLAUDE),
                                 ("b a rules file of the repository", "rules/link.md:1", LEAVES_REPO)):
            with self.subTest(label):
                self.assertFalse(set("();") & set(why))
                box = self.fresh()
                (box.tmp / "outside.md").write_text(f"- Outside line.{NL}", encoding="utf-8")
                if cite.startswith("~"):
                    (box.home / ".claude" / "rules").mkdir(parents=True)
                    os.symlink(box.tmp / "outside.md", box.home / ".claude" / "rules" / "link.md")
                else:
                    os.symlink(box.tmp / "outside.md", box.top / "rules" / "link.md")
                    base.git(box.top, "add", "rules")
                    box.commit(box.top, "link")
                box.fails(box.order(text=box.variant(cite=cite)), f"order: premise: cannot read {cite} ({why}); a "
                          "question file in the write list needs every cited rules line read at the seal")
                proc = box.run_check("order", str(box.order(text=box.variant(cite=cite, question=False))))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual([{"cite": cite, "kind": cite.startswith("~") and "user" or "rule", "line": None,
                                   "reason": why}], box.seal_data()["entries"][0]["premise"]["cites"])

    def test_user_layer_path_closed_list(self):
        def user_box():
            box = self.fresh()
            rules = box.home / ".claude" / "rules"
            rules.mkdir(parents=True)
            (rules / "main-note.md").write_text("# Note\n- Write the summary first.\n", encoding="utf-8")
            (box.home / ".claude" / "CLAUDE.md").write_text("- Answer in short lines.\n", encoding="utf-8")
            return box

        for label, cite, line in (
                ("a a user rules file", "~/.claude/rules/main-note.md:2", "- Write the summary first."),
                ("e the user CLAUDE.md", "~/.claude/CLAUDE.md:1", "- Answer in short lines.")):
            with self.subTest(label):
                box = user_box()
                path = box.asked(card(rule_line(line, cite), TYPES), text=box.variant(cite=cite))
                self.assertEqual("user", box.seal_data()["entries"][0]["premise"]["cites"][0]["kind"])
                box.closes(path, "--judged", "C8")
        for label, cite in (("b a home path outside the closed list", "~/other/rules/note.md:2"),
                            ("c an absolute path", "/abs/rules/note.md:2")):
            with self.subTest(label):
                box = user_box()
                box.fails(box.order(text=box.variant(cite=cite)), f"order: premise: {cite} is outside the closed list")
        with self.subTest("d the order of b without a question file"):
            box = user_box()
            proc = box.run_check("order", str(box.order(text=box.variant(cite="~/other/rules/note.md:2",
                                                                          question=False))))
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            self.assertNotIn("order: premise:", proc.stdout)

    def test_order_refuses_an_unreadable_cite_only_for_a_question_order(self):
        for label, cite, why in (("a past the end", "rules/sample-rules.md:99", "the line is past the end of the file"),
                                 ("b a missing file", "rules/missing.md:1", "the file is missing"),
                                 ("c an empty line", "rules/sample-rules.md:2", "the line is empty")):
            with self.subTest(label):
                box = self.fresh()
                box.fails(box.order(text=box.variant(cite=cite)), f"order: premise: cannot read {cite} ({why}); "
                          "a question file in the write list needs every cited rules line read at the seal")
                proc = box.run_check("order", str(box.order(text=box.variant(cite=cite, question=False))))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual([{"cite": cite, "kind": "rule", "line": None, "reason": why}],
                                 box.seal_data()["entries"][0]["premise"]["cites"])
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        with self.subTest("r2"):
            for ch in LB_CHARS:
                box = self.fresh()
                box.commit_rules(lines[:3] + [f"- Keep recorded runs.{ch}Never rewrite them unless a reviewer signs "
                                              f"off.\n"] + lines[4:])
                box.fails(box.order(text=box.variant()), f"order: premise: cannot read {CITE} ({LB_REASON})")
                proc = box.run_check("order", str(box.order(text=box.variant(question=False))))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual([{"cite": CITE, "kind": "rule", "line": None, "reason": LB_REASON}],
                                 box.seal_data()["entries"][0]["premise"]["cites"], hex(ord(ch)))
        with self.subTest("r3"):
            box = self.fresh()
            box.commit_rules(lines[:3] + [f"- Keep recorded runs.{chr(0x2028)}Never rewrite them unless a reviewer "
                                          f"signs off.\n"] + lines[4:])
            proc = box.run_check("order", str(box.order()))
            self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn(f"order: premise: cannot read {CITE} ({LB_REASON})", proc.stdout)
            self.assertFalse(box.seal_path().exists())
        with self.subTest("r5"):
            box = self.fresh()
            box.commit_rules(lines + [f"- Many line {n}.\n" for n in range(1, 101)])
            cites = [f"rules/sample-rules.md:{n}" for n in (1, 3, 4, 5, 6)] + \
                [f"rules/sample-rules.md:{n}" for n in range(7, 103)]
            self.assertEqual(101, len(set(cites)))
            many = "".join(f"- `{c}`\n" for c in cites)
            asked = box.variant().replace(TASK, many)
            out = box.fails(box.order(text=asked), f"order: premise: cannot read {cites[-1]} (too many citations in "
                                                   f"the order (the first 100 are read))")
            self.assertEqual(1, out.count("order: premise:"), out)
            proc = box.run_check("order", str(box.order(text=box.variant(question=False).replace(TASK, many))))
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            held = box.seal_data()["entries"][0]["premise"]["cites"]
            self.assertEqual(101, len(held))
            self.assertEqual([cites[-1]], [c["cite"] for c in held if c["line"] is None])

    def test_seal_holds_the_cited_line(self):
        self.dispatch()
        self.assertEqual({"cites": [{"cite": CITE, "kind": "rule", "line": LINE4}], "layer": {"rule-files": []}},
                         self.seal_data()["entries"][0]["premise"])
        with self.subTest("b1"):
            box = self.fresh()
            path = box.asked(fixture("card-full.md"))
            data = box.seal_data()
            data["entries"][0]["premise"]["cites"] = 5
            data["entries"][0]["premise"]["layer"]["rule-files"] = 7
            box.seal_path().write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                       encoding="utf-8")
            proc = box.close(path, "--judged", "C8")
            self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn(f"close: question: .improve/engine/demo-question.md: {CITE} {NOT_READ}", proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)

    def test_first_seal_decides_and_reseal_keeps_it(self):
        partial = fixture("card-partial.md")
        with self.subTest("i a first entry without premise stays outside after a reseal"):
            box = self.fresh()
            path = box.asked(partial)
            box.drop_premise(first_only=True)
            box.reseal(path)
            self.assertIn("premise", box.seal_data()["entries"][1])
            self.assertEqual([], box.question_lines(box.closes(path, "--judged", "C8")))
        with self.subTest("ii a first entry with premise stays inside after a reseal"):
            box = self.fresh()
            path = box.asked(partial)
            box.reseal(path)
            box.refuses(path, f"the text shown for {CITE} {WHOLE}")
        with self.subTest("iii an order sealed before the check is not refused at a reseal"):
            box = self.fresh()
            path = box.asked(partial)
            box.drop_premise(first_only=True)
            box.amend(path, "- 물음 파일이 `rules/sample-rules.md:99`도 인용한다.\n")
            self.assertIn("order: PASS", box.reseal(path))
        with self.subTest("iv a reseal keeps the line the baseline entry read"):
            box = self.fresh()
            path = box.asked(fixture("card-full.md"), text=box.variant(rules_item=True))
            box.rules_file("".join(fixture("rules-sample.md").splitlines(keepends=True)[:3]))
            box.reseal(path)
            entries = box.seal_data()["entries"]
            self.assertEqual(LINE4, entries[0]["premise"]["cites"][0]["line"])
            self.assertEqual(entries[0]["premise"]["cites"], entries[1]["premise"]["cites"])
            box.closes(path, "--judged", "C8")


class CloseReadsTheSealTests(QuestionCase):
    def test_close_after_rule_line_edit_passes(self):
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        edited = "- Keep every benchmark run for a year.\n"
        for label, text, question, passes in (
                ("a line 4 changed, the card shows the sealed line", lines[:3] + [edited] + lines[4:],
                 rule_line(LINE4), True),
                ("b line 4 changed, the card shows the new line", lines[:3] + [edited] + lines[4:],
                 rule_line(edited.strip()), False),
                ("c1 two lines added above", lines[:1] + ["added one\n", "added two\n"] + lines[1:],
                 rule_line(LINE4), True),
                ("c2 the file cut to three lines", lines[:3], rule_line(LINE4), True)):
            with self.subTest(label):
                box = self.fresh()
                path = box.asked(card(question, TYPES), text=box.variant(rules_item=True))
                box.rules_file("".join(text))
                if passes:
                    box.closes(path, "--judged", "C8")
                else:
                    box.refuses(path, f"the text shown for {CITE} {WHOLE}")
        with self.subTest("d a cite of a missing line appended to the order after the seal is not read at the close"):
            box = self.fresh()
            path = box.asked(card(rule_line(LINE4), TYPES))
            box.amend(path, "- 다음 단계는 `rules/sample-rules.md:99`를 본다.\n")
            box.closes(path, "--judged", "C8", "--order-amended")

    def test_missing_question_file_is_refused(self):
        path = self.asked(None)
        self.refuses(path, "close: question: .improve/engine/demo-question.md is in the write list but does not exist")
        with self.subTest("f1"):
            box = self.fresh()
            path = box.asked(None)
            (box.area / "demo-question.md").write_bytes(b"# Question\n\xff\xfe not text\n")
            box.refuses(path, "close: question: .improve/engine/demo-question.md cannot be read")

    def test_question_without_rule_cite_passes(self):
        for label, question in (("i no cite", card("Pick one of the two cache folders.\n")),
                                ("ii a cite of a plain document", card("See docs/guide.md:3 for the wording.\n"))):
            with self.subTest(label):
                box = self.fresh()
                out = box.closes(box.asked(question), "--judged", "C8")
                self.assertEqual([], box.question_lines(out))
        for label, text, cites in (
                ("iii no question file, the order cites a rules line", None, [{"cite": CITE, "kind": "rule",
                                                                               "line": LINE4}]),
                ("iv an order without a cite", "plain", [])):
            with self.subTest(label):
                box = self.fresh()
                order = box.variant(question=False) if text is None else \
                    base.CLOSE_FIXTURE.read_text(encoding="utf-8").replace("NAME", "demo")
                path = box.order(text=order)
                proc = box.run_check("order", str(path))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertNotIn("order: premise:", proc.stdout)
                self.assertEqual({"cites": cites, "layer": {"rule-files": []}},
                                 box.seal_data()["entries"][0]["premise"])
                box.work()
                box.review()
                out = box.closes(path, "--judged", "C8")
                self.assertEqual([], box.question_lines(out))

    def test_project_layer_rule_files_decide_what_is_a_rules_file(self):
        cite = "docs/handbook.md:3"
        question = card(f"The step line is {cite} today.\n", TYPES)
        for label, section, refused in (
                ("a the premise section lists the file", "\n## premise\nrule-files: docs/handbook.md\n", True),
                ("b no premise section", "", False),
                ("c a bad item and off are not applied",
                 "\n## premise\nrule-files: docs/handbook.md\nrule-files: ../outside.md\noff: true\n", True)):
            with self.subTest(label):
                box = self.fresh()
                (box.top / "docs").mkdir()
                (box.top / "docs" / "handbook.md").write_text("# Handbook\n\n- Write each step as one line.\n",
                                                              encoding="utf-8")
                base.git(box.top, "add", "docs")
                box.commit(box.top, "docs")
                box.layer(section)
                path = box.asked(question, text=box.variant(cite=cite))
                held = box.seal_data()["entries"][0]["premise"]
                if refused:
                    self.assertEqual({"rule-files": ["docs/handbook.md"]}, held["layer"])
                    self.assertEqual("- Write each step as one line.", held["cites"][0]["line"])
                    box.refuses(path, f"{cite} has no {RULE} line that shows it")
                else:
                    self.assertEqual({"cites": [], "layer": {"rule-files": []}}, held)
                    box.closes(path, "--judged", "C8")


class ResealLineTests(QuestionCase):
    """The close of a resealed order with a question file reads again the rules file lines its baseline entry holds
    and lists each one that reads differently now, or cannot be read now, as a `close: main to sort:` line; the list
    changes no verdict and no exit code, and a seal edited by hand cannot make this reading end the close with an
    error, though the question check can still refuse such a seal with exit 6."""

    NOT_NAMED = "the seal no longer names it as a rules file line"

    @staticmethod
    def differs(cite):
        return f"close: main to sort: resealed: rules line {cite} reads differently now than in the seal"

    @staticmethod
    def unreadable(cite, why):
        return f"close: main to sort: resealed: rules line {cite} cannot be read now ({why})"

    @staticmethod
    def rules_lines(out):
        return [ln for ln in out.splitlines() if "resealed: rules line" in ln]

    def closed(self, box, path, code):
        """The close of `path` in `box` with C8 confirmed: no traceback, exit `code`; its stdout."""
        proc = box.close(path, "--judged", "C8")
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout

    def test_reseal_close_lists_a_rules_line_that_reads_differently_now(self):
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        edited = "".join(lines[:3] + [f"- Keep every benchmark run for a year.{NL}"] + lines[4:])
        question = card(rule_line(LINE4), TYPES)
        with self.subTest("a changed"):
            box = self.fresh()
            path = box.asked(question, text=box.variant(rules_item=True))
            box.rules_file(edited)
            box.reseal(path)
            self.assertEqual([self.differs(CITE)], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("b unchanged"):
            box = self.fresh()
            path = box.asked(question, text=box.variant(rules_item=True))
            box.reseal(path)
            self.assertEqual([], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("c past the end"):
            box = self.fresh()
            path = box.asked(question, text=box.variant(rules_item=True))
            box.rules_file("".join(lines[:3]))
            box.reseal(path)
            self.assertEqual([self.unreadable(CITE, PAST_END)], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("d not resealed"):
            box = self.fresh()
            path = box.asked(question, text=box.variant(rules_item=True))
            box.rules_file(edited)
            self.assertEqual([], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("e no question file"):
            box = self.fresh()
            path = box.asked(None, text=box.variant(question=False))
            box.rules_file(edited)
            box.reseal(path)
            self.assertEqual([], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("f first entry without premise"):
            box = self.fresh()
            path = box.asked(question, text=box.variant(rules_item=True))
            box.drop_premise(first_only=True)
            box.reseal(path)
            box.rules_file(edited)
            self.assertEqual([], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("g user layer under the home it is given"):
            box = self.fresh()
            mine, said = "~/.claude/rules/sample-user.md:2", "- Ask before a step that cannot be undone."
            folder = box.home / ".claude" / "rules"
            folder.mkdir(parents=True)
            (folder / "sample-user.md").write_text(f"# User rules{NL}{said}{NL}", encoding="utf-8")
            path = box.asked(card(rule_line(said, mine), TYPES), text=box.variant(cite=mine))
            box.reseal(path)
            (folder / "sample-user.md").write_text(f"# User rules{NL}- Ask after every step.{NL}", encoding="utf-8")
            decoy = box.tmp / "decoy"  # the process home holds no user layer: only the --home folder may be read
            decoy.mkdir()
            proc = base.subprocess.run([sys.executable, str(base.SCRIPT), "close", "--judged", "C8", str(path),
                                        "--home", str(box.home)], capture_output=True, text=True, encoding="utf-8",
                                       cwd=str(box.top), timeout=60,
                                       env=dict(os.environ, HOME=str(decoy), USERPROFILE=str(decoy)))
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            self.assertEqual([self.differs(mine)], self.rules_lines(proc.stdout))
        with self.subTest("h dry run lists the same line"):
            box = self.fresh()
            path = box.asked(question, text=box.variant(rules_item=True))
            box.rules_file(edited)
            box.reseal(path)
            dry = box.close(path, "--dry-run", "--judged", "C8")
            self.assertNotIn("Traceback", dry.stderr)
            self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
            self.assertEqual([self.differs(CITE)], self.rules_lines(dry.stdout))
            self.assertEqual([self.differs(CITE)], self.rules_lines(self.closed(box, path, 0)))

    def test_reseal_close_line_ignores_a_mark_the_seal_holds(self):
        mark, first = chr(0xFEFF), f"{RULES}:1"
        lines = fixture("rules-sample.md").splitlines(keepends=True)
        self.assertEqual("# Sample rules" + NL, lines[0])
        for label, line1, held, listed in (
                ("a mark", mark + lines[0], mark + "# Sample rules", False),
                ("b mark and spaces", mark + "  " + lines[0], mark + "  # Sample rules", False),
                ("c two marks", mark + mark + lines[0], mark + "# Sample rules", False),
                ("d changed under a mark", mark + lines[0], mark + "# Other rules", True)):
            with self.subTest(label):
                box = self.fresh()
                box.commit_rules([line1] + lines[1:])
                path = box.asked(card(rule_line(held, first), TYPES), text=box.variant(cite=first))
                data = box.seal_data()  # the seal as a version before this one wrote it: the mark in the line text
                data["entries"][0]["premise"]["cites"][0]["line"] = held
                box.seal_path().write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + NL,
                                           encoding="utf-8")
                box.reseal(path)
                self.assertEqual(held, box.seal_data()["entries"][-1]["premise"]["cites"][0]["line"])
                self.assertEqual([self.differs(first)] if listed else [], self.rules_lines(self.closed(box, path, 0)))

    def test_reseal_close_line_survives_a_seal_edited_by_hand(self):
        cite = "docs/handbook.md:3"
        lines = fixture("rules-sample.md").splitlines(keepends=True)

        def edited(change, more=False):
            """An order that cites a project layer rules file line, resealed, its baseline entry changed by `change`
            and written with ASCII escapes."""
            box = self.fresh()
            if more:  # the rules file holds 126 lines
                box.commit_rules(lines + [f"- Many line {n}.{NL}" for n in range(7, 127)])
            (box.top / "docs").mkdir()
            (box.top / "docs" / "handbook.md").write_text(f"# Handbook{NL}{NL}- Write each step as one line.{NL}",
                                                          encoding="utf-8")
            base.git(box.top, "add", "docs")
            box.commit(box.top, "docs")
            box.layer(f"{NL}## premise{NL}rule-files: docs/handbook.md{NL}")
            path = box.asked(card(rule_line("- Write each step as one line.", cite), TYPES),
                             text=box.variant(cite=cite))
            box.reseal(path)
            data = box.seal_data()
            change(data["entries"][-1]["premise"], data["entries"][-1])
            box.seal_path().write_text(json.dumps(data, indent=1, sort_keys=True) + NL, encoding="utf-8")
            return box, path

        with self.subTest("a rule-files number"):
            box, path = edited(lambda p, e: p["layer"].update({"rule-files": 7}))
            self.assertEqual([self.unreadable(cite, self.NOT_NAMED)], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("b rule-files with a number"):
            box, path = edited(lambda p, e: p["layer"].update({"rule-files": [7, "docs/handbook.md"]}))
            self.assertEqual([], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("c cites number"):
            box, path = edited(lambda p, e: p.update({"cites": 5}))
            self.assertEqual([], self.rules_lines(self.closed(box, path, 6)))
        with self.subTest("d cite not named"):
            box, path = edited(lambda p, e: p["cites"].append({"cite": "rules/gone.md:3" + chr(0xD800), "kind": "rule",
                                                               "line": "x"}))
            self.assertIn("rules/gone.md:3" + chr(92) + "ud800", box.seal_path().read_text(encoding="utf-8"))
            want = ("close: main to sort: resealed: rules line rules/gone.md:3" + chr(92) + "ud800"
                    + " cannot be read now (the seal no longer names it as a rules file line)")
            self.assertEqual([want], self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("e more than 100"):
            box, path = edited(lambda p, e: p.update({"cites": [{"cite": f"{RULES}:{n}", "kind": "rule",
                                                                 "line": "stale"} for n in range(7, 108)]}),
                               more=True)
            self.assertEqual(101, len(box.seal_data()["entries"][-1]["premise"]["cites"]))
            out = self.closed(box, path, 6)
            self.assertEqual(100, sum(1 for ln in self.rules_lines(out) if ln.endswith("reads differently now than in "
                                                                                       "the seal")), out)
            self.assertEqual(1, out.splitlines().count("close: main to sort: resealed: the seal holds more than 100 "
                                                       "rules lines, only the first 100 were read again"), out)
        for label, change in (
                ("premise a text", lambda p, e: e.update({"premise": "x"})),
                ("layer a list", lambda p, e: p.update({"layer": ["docs/handbook.md"]})),
                ("cites item a number", lambda p, e: p["cites"].append(5)),
                ("cite a number", lambda p, e: p["cites"].append({"cite": 5, "kind": "rule", "line": "x"})),
                ("line None with a reason", lambda p, e: p["cites"].append({"cite": f"{RULES}:5", "kind": "rule",
                                                                            "line": None, "reason": PAST_END})),
                ("line a number", lambda p, e: p["cites"].append({"cite": f"{RULES}:5", "kind": "rule", "line": 7}))):
            with self.subTest("f other shapes", shape=label):
                box, path = edited(change)
                # a layer that is not a mapping holds no rule-files, as in a: the project layer cite is not named again
                listed = [self.unreadable(cite, self.NOT_NAMED)] if label == "layer a list" else []
                self.assertEqual(listed, self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("g a cite that holds a line break"):
            tail = "close: PASS"
            breaks = ((NL, "n"), (chr(13), "r"), (chr(0x1B), "x1b"), (chr(0x2028), "u2028"))
            box, path = edited(lambda p, e: p["cites"].extend({"cite": "rules/gone.md:3" + ch + tail, "kind": "rule",
                                                               "line": "x"} for ch, _ in breaks))
            want = [self.unreadable("rules/gone.md:3" + chr(92) + shown + tail, self.NOT_NAMED) for _, shown in breaks]
            self.assertEqual(want, self.rules_lines(self.closed(box, path, 0)))
        with self.subTest("h exactly 100"):
            box, path = edited(lambda p, e: p.update({"cites": [{"cite": f"{RULES}:{n}", "kind": "rule",
                                                                 "line": "stale"} for n in range(7, 107)]}),
                               more=True)
            self.assertEqual(100, len(box.seal_data()["entries"][-1]["premise"]["cites"]))
            out = self.closed(box, path, 6)
            self.assertEqual(100, sum(1 for ln in self.rules_lines(out) if ln.endswith("reads differently now than in "
                                                                                       "the seal")), out)
            self.assertEqual([], [ln for ln in out.splitlines() if "resealed: the seal holds more than" in ln], out)
        with self.subTest("i outside the closed list"):
            far = ("../up/rules/n.md:2", "/abs/rules/n.md:2", "~/.claude/rules/sub/n.md:2", "~/other/rules/n.md:2")
            box, path = edited(lambda p, e: p["cites"].extend({"cite": c, "kind": "outside", "line": "x"} for c in far))
            self.assertEqual([self.unreadable(c, self.NOT_NAMED) for c in far],
                             self.rules_lines(self.closed(box, path, 0)))


if __name__ == "__main__":
    unittest.main()
