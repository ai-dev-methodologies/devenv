"""The handoff carry-over on a large chain. A previous handoff in the old format holds every earlier Constraints and
Changes entry and every item of the two accumulated sections in its body; a small new handoff continues it, and
`handoff_state.py --carry` stores those entries in the history file once instead of writing them back. The inputs
copy only the form of real handoff files and are built here; every run uses a temporary HOME and a temporary git
repository."""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "scripts" / "handoff_state.py"
CHECKER = ROOT / "scripts" / "check_handoff.py"
VALID = ROOT / "tests" / "fixtures" / "check" / "valid.md"
SEP = " " + chr(0xB7) + " "  # the field separator of a history line and of a pointer
FAILED = "What Did NOT Work (and why)"
DISCARDED = "Discarded Hypotheses"


def set_body(text, title, body):
    """`text` with the lines between `## <title>` and the next `---` line replaced by a blank line, `body` and a
    blank line; the section is added before What Has NOT Been Tried Yet when `text` has none."""
    if f"## {title}" not in text.split("\n"):
        text = text.replace("## What Has NOT Been Tried Yet\n", f"## {title}\n\n---\n\n## What Has NOT Been Tried Yet\n", 1)
    lines = text.split("\n")
    start = lines.index(f"## {title}")
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "---")
    return "\n".join(lines[:start + 1] + [""] + list(body) + [""] + lines[end:])


def set_field(text, label, value):
    """`text` with the value of the `- **<label>:**` line replaced."""
    lines = text.split("\n")
    at = next(i for i, line in enumerate(lines) if line.startswith(f"- **{label}:**"))
    lines[at] = f"- **{label}:** {value}"
    return "\n".join(lines)


def failed_item(n):
    return (f"- **Approach {n:03d} that did not hold** - failed because: the run with setting {n} timed out after the "
            f"retry window closed, and the queue overflowed before the writer caught up")


def discarded_item(n):
    return (f"- **Hypothesis {n:03d} about the cause** - rejected because: the log of run {n} shows the writer "
            f"finished before the reader started")


def constraint(n):
    return f"keep module {n:03d} as it is, decided in /home/u/notes/decision-{n:03d}.md"


def change(n):
    return f'change {n} "widen step {n} as well" : step {n} narrow to step {n} wide'


class HandoffSlimTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.handoffs = self.home / ".claude" / "handoffs"
        self.handoffs.mkdir(parents=True)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        ident = ["-c", "user.name=t", "-c", "user.email=t" + chr(0x40) + "example.invalid", "-c", "commit.gpgsign=false"]
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8", newline="\n")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", *ident, "-C", str(self.repo), *args], capture_output=True, env=self.env(), check=True)
        (self.repo / ".git" / "info").mkdir(parents=True, exist_ok=True)  # hofhome-u1: K2
        (self.repo / ".git" / "info" / "exclude").write_text("/.devenv-handoff/\n", encoding="utf-8")  # hofhome-u1: K2
        self.base = VALID.read_text(encoding="utf-8").replace("**Toplevel:** /home/u/sample-project",
                                                              f"**Toplevel:** {self.repo.as_posix()}", 1)
        self.today = date.today().isoformat()

    def env(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("HANDOFF_CHECKER", "HANDOFF_LOG", "CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8",
                   HANDOFF_LOG=str(self.tmp / "runs.jsonl"))
        return env

    def run_script(self, *args):
        return subprocess.run([sys.executable, *[str(a) for a in args]], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env(), cwd=str(self.tmp))

    def carry(self, path):
        return self.run_script(STATE, self.repo, "--carry", path)

    def check(self, path):
        return self.run_script(CHECKER, path)

    def write(self, name, text, continues=None):
        if continues is not None:
            text = text.replace("**Continues:** none", f"**Continues:** {continues}", 1)
        path = self.handoffs / name
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def row(self, kind, text):
        return SEP.join((self.today, f"{kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}", kind, text))

    def history(self):
        found = sorted((self.repo / ".devenv-handoff").glob("history.md"))  # hofhome-u1: K1
        self.assertEqual(len(found), 1, found)
        return found[0]

    def section(self, path, title):
        lines = path.read_text(encoding="utf-8").split("\n")
        start = lines.index(f"## {title}") + 1
        end = next(i for i in range(start, len(lines)) if lines[i] == "---")
        return lines[start:end]

    def test_a_big_old_format_previous_file_gives_a_small_new_file_that_passes(self):
        failed, discarded = [failed_item(n) for n in range(400)], [discarded_item(n) for n in range(200)]
        constraints, changes = [constraint(n) for n in range(300)], [change(n) for n in range(20)]
        old = set_field(set_field(self.base, "Constraints", "; ".join(constraints)), "Changes", " | ".join(changes))
        prev = self.write("big-prev-session.tmp", set_body(set_body(old, FAILED, failed), DISCARDED, discarded))
        self.assertGreaterEqual(prev.stat().st_size, 100 * 1024)
        small = set_field(set_field(self.base, "Constraints", f"{constraint(400)}; {constraint(401)}"), "Changes", "none")
        small = set_body(set_body(small, FAILED, [failed_item(400)]), DISCARDED, [discarded_item(200)])
        new = self.write("big-new-session.tmp", small, continues=prev)
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        with self.subTest("the checker passes"):
            proc = self.check(new)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        with self.subTest("the new file is at most 5% of the previous one"):
            self.assertLessEqual(new.stat().st_size, prev.stat().st_size * 0.05,
                                 (new.stat().st_size, prev.stat().st_size))
        with self.subTest("every previous entry is in the history file once"):
            rows = self.history().read_bytes().decode("utf-8").split("\n")[:-1]
            wanted = ([self.row("did-not-work", t) for t in failed] + [self.row("discarded", t) for t in discarded]
                      + [self.row("constraint", t) for t in constraints] + [self.row("change", t) for t in changes])
            self.assertEqual([rows.count(w) for w in wanted], [1] * len(wanted))
            self.assertEqual(len(rows), len(wanted) + 2)  # and the two new items of this file

    def test_an_old_format_pair_still_passes_the_checker(self):
        a, b, x = failed_item(1), failed_item(2), failed_item(3)
        d, y = discarded_item(1), discarded_item(2)
        history = self.tmp / "pair-history.md"
        history.write_text("\n".join([self.row("did-not-work", t) for t in (a, b, x)]
                                     + [self.row("discarded", t) for t in (d, y)]) + "\n", encoding="utf-8", newline="\n")
        prev = self.write("pair-prev-session.tmp", set_body(set_body(self.base, FAILED, [a, b]), DISCARDED, [d]))

        def short(text, number):
            return text[:text.index("**", 4) + 2] + f"{SEP}L{number}"

        text = set_body(self.base, FAILED, [f"History: {history}{SEP}3 entries", short(a, 1), short(b, 2), f"{x}{SEP}L3"])
        text = set_body(text, DISCARDED, [f"History: {history}{SEP}2 entries", short(d, 4), f"{y}{SEP}L5"])
        new = self.write("pair-new-session.tmp", text, continues=prev)
        proc = self.check(new)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def project_history(self):
        """The project history file `--carry` writes and the checker reads, its path built here with hashlib."""
        return self.repo / ".devenv-handoff" / "history.md"  # hofhome-u1: K1

    def assert_kept(self, earlier, new):
        """Every earlier text is the text of a history line or stands in the new file."""
        path = self.project_history()
        rows = path.read_bytes().decode("utf-8").split("\n") if path.is_file() else []
        stored = {row.split(SEP, 3)[3] for row in rows if row.count(SEP) >= 3}
        body = new.read_text(encoding="utf-8")
        self.assertEqual([t for t in earlier if t not in stored and t not in body], [])

    def test_the_earlier_text_is_in_the_history_file_or_in_the_new_file(self):
        def goal(text, constraints, changes):
            return set_field(set_field(text, "Constraints", "; ".join(constraints) or "none"), "Changes",
                             " | ".join(changes) or "none")

        def small(n):  # a new file of the new kind: no earlier entry, one new item
            return set_body(set_body(goal(self.base, [], []), FAILED, [failed_item(n)]), DISCARDED, [])

        with self.subTest("old format items, constraints and changes"):
            failed, discarded = [failed_item(1), failed_item(2)], [discarded_item(1)]
            constraints, changes = [constraint(1), constraint(2)], [change(1)]
            prev = self.write("keep-old-prev-session.tmp", set_body(set_body(goal(self.base, constraints, changes),
                                                                             FAILED, failed), DISCARDED, discarded))
            new = self.write("keep-old-new-session.tmp", small(3), continues=prev)
            self.assertEqual(self.carry(new).returncode, 0)
            proc = self.check(new)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assert_kept(failed + discarded + constraints + changes, new)
        with self.subTest("shortened items of the earlier format"):
            rows = [self.row("did-not-work", failed_item(n)) for n in (20, 21)]
            history = self.project_history()
            history.parent.mkdir(parents=True, exist_ok=True)
            with history.open("a", encoding="utf-8", newline="\n") as f:
                f.write("".join(row + "\n" for row in rows))
            number = len(history.read_bytes().decode("utf-8").split("\n")) - 1  # the line of the last row
            shortened = [failed_item(n)[:failed_item(n).index("**", 4) + 2] + f"{SEP}L{number - 21 + n}" for n in (20, 21)]
            prev = self.write("keep-short-prev-session.tmp",
                              set_body(self.base, FAILED, [f"History: {history}{SEP}2 entries"] + shortened))
            new = self.write("keep-short-new-session.tmp", small(22), continues=prev)
            self.assertEqual(self.carry(new).returncode, 0)
            proc = self.check(new)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assert_kept([failed_item(20), failed_item(21)], new)
        with self.subTest("a numbered list that is not an item"):
            numbered = ["1. tried a fixed sleep and the queue overflowed", "2. tried unbounded retry and it never gave up"]
            prev = self.write("keep-list-prev-session.tmp", set_body(self.base, FAILED, numbered))
            new = self.write("keep-list-new-session.tmp", small(30), continues=prev)
            self.assertEqual(self.carry(new).returncode, 0)
            proc = self.check(new)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assert_kept(numbered, new)
        failed, constraints, changes = [failed_item(40), failed_item(41)], [constraint(40)], [change(40)]
        twice = set_body(goal(self.base, constraints, changes), FAILED, failed) + (
            f"\n## {FAILED}\n\n{failed_item(42)}\n\n---\n")  # a section head that comes twice: --carry exits 2
        prev = self.write("keep-twice-prev-session.tmp", twice)
        with self.subTest("--carry exits 2 and the earlier text is not copied"):
            new = self.write("keep-twice-new-session.tmp", small(43), continues=prev)
            self.assertEqual(self.carry(new).returncode, 2)
            proc = self.check(new)
            self.assertEqual(proc.returncode, 1, proc.stdout)
        with self.subTest("--carry exits 2 and the earlier text is copied as it is"):
            copied = set_body(goal(self.base, constraints, changes), FAILED, failed + [failed_item(43)])
            new = self.write("keep-copied-new-session.tmp", set_body(copied, DISCARDED, []), continues=prev)
            self.assertEqual(self.carry(new).returncode, 2)
            proc = self.check(new)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assert_kept(failed + constraints + changes, new)

    def test_resume_runs_on_a_file_with_empty_accumulated_sections(self):
        prev = set_body(set_body(self.base, FAILED, [failed_item(1), failed_item(2)]), DISCARDED, [discarded_item(1)])
        prev = self.write("resume-prev-session.tmp", prev)
        text = set_field(set_field(self.base, "Constraints", "none"), "Changes", "none")
        new = self.write("resume-new-session.tmp", set_body(set_body(text, FAILED, []), DISCARDED, []), continues=prev)
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        empty = ["", f"History: {self.history()}{SEP}0 entries", ""]
        with self.subTest("both sections hold the History line only"):
            self.assertEqual(self.section(new, FAILED), empty)
            self.assertEqual(self.section(new, DISCARDED), empty)
        proc = self.run_script(STATE, self.repo, "--resume", new)
        with self.subTest("the resume path runs and the checker passes"):
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("handoff check: exit 0", proc.stdout)
            self.assertNotIn("[FAIL]", proc.stdout)


if __name__ == "__main__":
    unittest.main()
