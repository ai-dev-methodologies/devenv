"""Tests for memo refusewhy D1 and D2 of scripts/hook_read.py: when the subagent closed allow list (guard 14) refuses a
command, the refusal text is the fixed text, a blank and `Refused here: <kind>[; <kind>...].`, every kind the command
hits once, in the order of its first place in the command; the two program kinds carry up to three first program
words of `[A-Za-z0-9_-]{1,32}`; no other command text is carried. The pass or refusal of every call and its guard
number stay as at the parent commit 5d12e31 (the table PARENT, computed once from that commit's scripts).

Every test calls the judgement functions in this process, in a temporary git repository with
`.improve/state/dispatch-seal`, HOME pointed at a temporary folder and the process in the repository's folder. The
expected texts are written out here, not taken from the implementation. Only made-up paths are used. This module
imports no other test module.
"""
import importlib.util
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name, folder=SCRIPTS):
    spec = importlib.util.spec_from_file_location(f"{name}_refusewhy", folder / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
FIXED = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. A subagent command that names "
         "an engine script, the order seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file "
         "(-verdict) runs only as a read (cat, head, tail, grep, rg, sed -n, wc, ls, jq, find, git "
         "diff/log/show/status), a test run (python -m unittest; before the script, python takes only -I, -B, -u and "
         "`uv run` only --no-project, --frozen, --directory, --python or -p with a version; a `nice` or `timeout "
         "<number>` prefix is allowed), an engine read "
         "(dispatch order --dry-run, dispatch "
         "audit, review status, lanes table/check) or a review lane's verdict heredoc, with no `$` (outside `$?` in an "
         "echo segment), backtick, other heredoc or write into those places. An `echo` segment (words of ASCII "
         "letters, digits, quotes, `_-.,:/=+%@` and `$?` only, none starting with `=`) is allowed too; read a test "
         "run's end state from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). "
         "Say in your return what should be run.")
KINDS = ("variable assignment", "$ character", "backtick", "heredoc or here-string", "group or brace",
         "background or case separator", "unreadable command", "verdict file written by an implementation tier",
         "write into a guarded place", "echo outside the accepted form", "option not in the table",
         "known program in a form not on the list", "segment not on the list")
UNCLASSIFIED = "form the guard cannot classify"
TIMED_OUT = "not explained: time limit"  # fix pass 1: the refusal is decided, its explanation ran out of time
FOLDER = " after a folder change the guard cannot follow"
WORD = r"[A-Za-z0-9_][A-Za-z0-9_-]{0,31}"  # fix pass 1 (review L): no word starting with `-`
OPTION = r"-{1,2}[A-Za-z0-9][A-Za-z0-9-]{0,30}"  # memo optable D3: the option word of `option not in the table`
ONE = "|".join([re.escape(k) for k in KINDS[:9]] + [re.escape(KINDS[9]) + f"(?:{re.escape(FOLDER)})?"]
               + [re.escape(KINDS[10]) + rf"(?: \({OPTION}(?:, {OPTION}){{0,2}}\))?"]
               + [re.escape(k) + rf"(?: \({WORD}(?:, {WORD}){{0,2}}\))?" for k in KINDS[11:]])
GRAMMAR = re.compile(rf" Refused here: (?:{ONE})(?:; (?:{ONE}))*\.")
R = "uv run --no-project python scripts/test_runner.py --root ."
VERDICT = "cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\nH 0\nDEVENV_VERDICT_EOF"
TYPES = {"g": "general-purpose", "i": "impl-def", "r": "review-def"}
AGENT, SESSION = "a0123456789abcdef", "00000000-0000-4000-8000-000000000001"

# (command, type, the text after "Refused here: " without its full stop): one kind each, every kind of the list
ONE_KIND = (
    ("W=x cat scripts/records.py", "g", "variable assignment"),
    ("W=private; cat scripts/records.py", "g", "variable assignment"),
    ("nice -n 5 W=x cat scripts/records.py", "g", "variable assignment"),
    ("grep '$x' scripts/records.py", "g", "$ character"),
    ("cat scripts/records.py > $F", "g", "$ character"),  # a write whose target holds `$` is said by `$` alone
    ("grep '`x`' scripts/records.py", "g", "backtick"),
    (f"{R} <<< x", "g", "heredoc or here-string"),
    ("cat scripts/records.py <<'X'\nx\nX", "g", "heredoc or here-string"),
    ("cat scripts/records.py <<-X\n\tx\nX", "g", "heredoc or here-string"),
    ("cat scripts/records.py <<TAG\nTAG", "g", "heredoc or here-string"),  # fix pass 1 (H3): an empty body
    ("cat > scripts/records.py <<< y", "g", "heredoc or here-string"),  # its segment counts as this kind only
    ("grep '<<<' scripts/records.py", "g", "heredoc or here-string"),  # a quoted operator segment_allowed reads
    ("( cat scripts/records.py )", "g", "group or brace"),
    ("{ cat scripts/records.py; }", "g", "group or brace"),
    (f"( {R} ; echo x )", "g", "group or brace"),
    ("cat scripts/records.py & true", "g", "background or case separator"),
    ("cat scripts/records.py &| true", "g", "background or case separator"),
    ("cat scripts/records.py ;; true", "g", "background or case separator"),
    ("cat scripts/records.py ;& true", "g", "background or case separator"),
    ("cat scripts/records.py 'x", "g", "unreadable command"),
    (VERDICT, "i", "verdict file written by an implementation tier"),
    ("cat scripts/records.py > scripts/records.py", "g", "write into a guarded place"),
    ("cat notes/a >> .improve/state/review-rounds.tsv; cat scripts/records.py", "g", "write into a guarded place"),
    # fix pass 1 (H8): a test runner whose `--log` writes into a guarded place
    ("uv run --no-project scripts/test_runner.py --log .improve/state/x.log", "g", "write into a guarded place"),
    ("python3 scripts/test_runner.py --log=.improve/state/x.log", "g", "write into a guarded place"),
    ("cat scripts/records.py; echo ~", "g", "echo outside the accepted form"),
    ("echo ok | cat scripts/records.py", "g", "echo outside the accepted form"),
    ("cd - && echo ok | cat scripts/records.py", "g", "echo outside the accepted form"),  # the pipe, not the folder
    # mutant pass: an echo its own characters keep out says no folder change, though the command holds one
    ("cd - && cat scripts/records.py; echo ~", "g", "echo outside the accepted form"),
    ("cd - && cat scripts/records.py; echo =cat", "g", "echo outside the accepted form"),
    ("cd - && cat scripts/records.py; >/tmp/x echo ok", "g", "echo outside the accepted form"),
    # fix pass 2 (judge M1): an echo that names a closed name itself is out from the call folder too, so the folder
    # change is not the only reason; with two echo segments the words are added only when it is for both
    ("cd - && cat notes/a; echo test_runner.py", "g", "echo outside the accepted form"),
    (f"cd - && {R} ; echo ok ; echo scripts/records.py", "g", "echo outside the accepted form"),
    ("cat notes/a; echo scripts/test_runner.py", "g", "echo outside the accepted form"),
    (f"cd - && {R} ; echo done", "g", "echo outside the accepted form after a folder change the guard cannot follow"),
    ("cat scripts/records.py; cd a b && echo ok", "g",
     "echo outside the accepted form after a folder change the guard cannot follow"),
    ("sed -i s/a/b/ scripts/records.py", "g", "known program in a form not on the list (sed)"),
    ("git commit -m x scripts/records.py", "g", "known program in a form not on the list (git)"),
    ("python3 -c 1 scripts/records.py", "g", "known program in a form not on the list (python3)"),
    ("uv pip install scripts/records.py", "g", "known program in a form not on the list (uv)"),
    ("cat scripts/records.py; find . -delete", "g", "known program in a form not on the list (find)"),
    ("rg --pre x y scripts/records.py", "g", "known program in a form not on the list (rg)"),
    ("scripts/records.py add x", "g", "known program in a form not on the list"),  # a path is no word
    ("records.py add x", "g", "known program in a form not on the list"),  # `.` is outside the word grammar
    ("cat scripts/records.py >", "g", "known program in a form not on the list (cat)"),  # no redirection target
    # memo optable: `timeout <number>` is taken off now, so these use a duration with a suffix, not taken off
    (f"timeout 500s {R}", "g", "segment not on the list (timeout)"),
    (f"nice timeout 5s {R}", "g", "segment not on the list (timeout)"),
    (f"nice -n 10 timeout 500s {R}", "g", "segment not on the list (timeout)"),
    ("timeout 1s ls # > scripts/records.py", "g", "segment not on the list (timeout)"),  # a comment is no word
    ("python3 -O scripts/test_runner.py --root .", "g", "option not in the table (-O)"),  # memo optable D3
    ("nice -n5 probe scripts/records.py", "g", "segment not on the list (probe)"),  # fix pass 1 (H10)
    # fix pass 1: no word where the program word is not sure: a quoted operator (H4), a redirection joined to the
    # word (H5), a quoted program word; and none that starts with `-` (review L)
    ("'>out' marker scripts/records.py", "g", "segment not on the list"),
    ("probe2>/dev/null scripts/records.py", "g", "segment not on the list"),
    ("cat scripts/records.py; \"quotedprog\" x", "g", "segment not on the list"),
    ("nice --adjustment 5 cat scripts/records.py", "g", "segment not on the list"),
    ("grep -n main scripts/dispatch_check.py | /tmp/x/cut -c1-80; echo $?", "g", "segment not on the list"),
    ("cat scripts/records.py; ./echo ok", "g", "segment not on the list"),
    ("cat scripts/records.py \\", "g", "segment not on the list"),  # the words cannot be split
    (">/tmp/x; cat scripts/records.py", "g", "segment not on the list"),  # no program
    ("cat scripts/records.py; /tmp/secret-name/x y", "g", "segment not on the list"),
)
# two or three kinds (and one more), in the order of their first place in the command, a tie in the list's order
MANY_KINDS = (
    (f"W=x; {R} $W; echo $HOME", "g", "variable assignment; $ character; echo outside the accepted form"),
    (f"{R} ; echo ${{PIPESTATUS[0]}}", "g", "$ character; group or brace"),
    ("cat scripts/records.py > scripts/records.py; timeout 5 ls", "g",
     "write into a guarded place"),  # memo optable D3: the taken `timeout` prefix is no reason
    ("cat scripts/records.py; $X y", "g", "$ character; segment not on the list"),  # one place: the list's order
    # fix pass 1: a write at its redirection's place (H6), an assignment with a write (H7), the program kind after a
    # `$` target, an assignment or a write (review M)
    ("cat '$x' > scripts/records.py", "g", "$ character; write into a guarded place"),
    ("W=x cat scripts/records.py > scripts/records.py", "g", "variable assignment; write into a guarded place"),
    ("timeout 500 uv run --no-project python scripts/test_runner.py --root . > $LOG 2>&1", "g",
     "$ character"),
    ("W=x timeout 5 cat scripts/records.py", "g", "variable assignment"),
    ("timeout 5 cat scripts/records.py > scripts/records.py", "g",
     "write into a guarded place"),
    # fix pass 2 (judge M2): one kind hit at a later place first and at an earlier place after it keeps the earlier
    ("python3 scripts/test_runner.py --log .improve/state/x '$' > .improve/state/y", "g",
     "write into a guarded place; $ character"),
    # fix pass 2 (judge M3): each program check with an assignment or a guarded write in the same segment
    ("W=x sed -i s/a/b/ scripts/records.py", "g", "variable assignment; known program in a form not on the list (sed)"),
    ("sed -i s/a/b/ scripts/records.py > scripts/records.py", "g",
     "known program in a form not on the list (sed); write into a guarded place"),
    ("W=x git commit -m x scripts/records.py", "g",
     "variable assignment; known program in a form not on the list (git)"),
    ("W=x find . -delete scripts/records.py", "g",
     "variable assignment; known program in a form not on the list (find)"),
    ("W=x rg --pre x y scripts/records.py", "g", "variable assignment; known program in a form not on the list (rg)"),
    ("W=x uv pip install scripts/records.py", "g", "variable assignment; known program in a form not on the list (uv)"),
    ("W=x uv run --with x scripts/test_runner.py --root .", "g",
     "variable assignment; option not in the table (--with)"),  # memo optable fix pass 1: `--with` out of the table
    ("W=x python3 -c 1 scripts/records.py", "g",
     "variable assignment; known program in a form not on the list (python3)"),
    ("W=x scripts/records.py add x", "g", "variable assignment; known program in a form not on the list"),
    ("W=x timeout 5 echo ok scripts/records.py", "g", "variable assignment; echo outside the accepted form"),
    ("W=x echo ok; cat scripts/records.py", "g", "variable assignment; echo outside the accepted form"),
    # fix pass 1 (review H2): with a group character no word is carried, from a group of three segments, `$( )`,
    # `$(( ))` or an array `A=( )`
    ("A=(privateval other); cat scripts/records.py", "g", "variable assignment; group or brace; segment not on the list"),
    ("cat scripts/records.py $((secretnum + 1))", "g", "$ character; group or brace; segment not on the list"),
    ("( a1 scripts/records.py; b2 x; c3 y )", "g", "group or brace; segment not on the list"),
    ("cat scripts/records.py; X=$(tokenabc)", "g",
     "variable assignment; $ character; group or brace; segment not on the list"),
    ("sed -i x scripts/records.py; timeout 1 ls; sed -i y z", "g",
     "known program in a form not on the list (sed)"),  # the first place counts
    ("python3 \"$X\" status", "g", "known program in a form not on the list (python3); $ character"),
    ("sed -i x scripts/records.py & W=1 true", "g",
     "known program in a form not on the list (sed); background or case separator; variable assignment"),
    ("tee x scripts/records.py; sed -i x y; git push; rg --pre x y; find . -delete", "g",
     "segment not on the list (tee); known program in a form not on the list (sed, git, rg)"),
    ("timeout 5 cat scripts/records.py & sed -i x scripts/records.py; echo `date`", "g",
     "background or case separator; known program in a form not on the list "
     "(sed); echo outside the accepted form; backtick"),  # the echo segment starts before its backtick
)
# what the refusal text must not carry, and the word limits (memo end condition 2)
LEAKS = (
    ("W=private; cat scripts/records.py", "private"),
    ("cat scripts/records.py; /tmp/secret-name/x y", "secret"),
    ("cat scripts/records.py; " + "b" * 33 + " x", "b" * 33),
    ("a1 scripts/records.py; a2 x; a3 x; a4 x", "a4"),
    ("cat scripts/records.py > /tmp/hidden-target/$F", "hidden"),
    ("grep 'quoted-text' scripts/records.py & true", "quoted"),
    ("A=(privateval other); cat scripts/records.py", "privateval"),  # fix pass 1 (review H2)
    ("cat scripts/records.py $((secretnum + 1))", "secretnum"),
    ("( a1 scripts/records.py; b2 x; c3 y )", "b2"),
    ("cat scripts/records.py; X=$(tokenabc)", "tokenabc"),
    ("cat scripts/records.py; echo $(datex)", "datex"),
    ("'>out' marker scripts/records.py", "marker"),  # fix pass 1 (H4)
    ("cat scripts/records.py <<TAG\nTAG", "TAG"),  # fix pass 1 (H3)
)
WORDS = (
    ("cat scripts/records.py; " + "b" * 32 + " x", "segment not on the list (" + "b" * 32 + ")"),
    ("cat scripts/records.py; " + "b" * 33 + " x", "segment not on the list"),
    ("a1 scripts/records.py; a2 x; a3 x; a4 x", "segment not on the list (a1, a2, a3)"),
    ("a1 scripts/records.py; a1 x; a2 x", "segment not on the list (a1, a2)"),
    ("sed -i x scripts/records.py; sed -i y z", "known program in a form not on the list (sed)"),
)


def make_project(top):
    """A git repository under `top` with the seal folder and the review tables, and a root whose agents folder holds
    an implementation tier `impl-def` and a review tier `review-def`; returns (root, home, proj)."""
    root, home, proj = top / "root", top / "home", top / "proj"
    for d in (root / "agents", home, proj):
        d.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    state = proj / ".improve" / "state"
    for d in (state / "dispatch-seal", proj / ".improve" / "engine", proj / ".claude" / "reports", proj / "notes",
              proj / "src", proj / "build"):
        d.mkdir(parents=True)
    (state / "review-rounds.tsv").write_text("k\t1\n", encoding="utf-8")
    (state / "review-running.tsv").write_text("", encoding="utf-8")
    for name, key in (("review-def", "disallowedTools: Write, Edit"), ("impl-def", "devenv-requires-order-line: x")):
        text = "\n".join(["---", f"name: {name}", "description: d", key, "---", "Body.", ""])
        (root / "agents" / f"{name}.md").write_text(text, encoding="utf-8")
    return root, home, proj


def call(command, kind, proj):
    return {"session_id": SESSION, "cwd": str(proj), "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": command}, "tool_use_id": "toolu_1", "agent_id": AGENT,
            "agent_type": TYPES[kind]}


def judge(module, command, kind, proj, root):
    """(closed_out, decision, guard number) of one subagent Bash call, as `module` judges it."""
    data = call(command, kind, proj)
    closed = module.closed_out(command, data, str(root))
    out, counters, _ = module.decide(data, str(root))
    decision = ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision") or "allow"
    return closed, decision, (counters or {}).get("guard")


# (type, command, closed_out, decision, guard) at the parent commit 5d12e31: computed once by calling judge() with
# the hook_read.py of `git archive 5d12e31 scripts baseline` unpacked in a temporary folder, in a project made by
# make_project(); the commands are the input strings of tests/test_tda.py and tests/test_echotime.py (those that need
# no temporary path) and the commands above. A test run calls no git for it. Memo optable changed nine rows, each a
# line of its "calls whose judgement changes": the `--cache-dir=/tmp/test_runner.py` and `--index=...` rows (now
# refused: options out of the uv table) and the seven `timeout <number>` rows (now passing).
PARENT = (
# --- parent table start
    ('g', 'cat .improve/engine/x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'ls src/*.py & true', True, 'deny', 14),
    ('g', 'python3 "$X" status', True, 'deny', 14),
    ('g', 'rm .improve/state/review-run*', True, 'deny', 10),
    ('g', 'rm .improve/state/review-runn*', True, 'deny', 10),
    ('g', 'rm .improve/state/review-ex*', True, 'deny', 4),
    ('g', 'rm -rf .improve/state/dispatch-s*', True, 'deny', 14),
    ('g', 'cat notes/x-verdict.md; echo ==', False, 'allow', None),
    ('g', 'cat .improve/engine/x-verdict.md; echo ==', True, 'deny', 14),
    ('g', 'cd .improve/engine && uniq /tmp/v x-verdict.md', True, 'deny', 14),
    ('g', 'python3 scripts/dispatch_check.py close /a/x-order.md', True, 'deny', 15),
    ('g', 'python3 ~/.claude/scripts/devenv_engine.py lanes add x', True, 'deny', 7),
    ('g', 'rm -rf .improve/state/dispatch-seal', True, 'deny', 14),
    ('g', 'rmdir .improve/state/dispatch-seal', True, 'deny', 14),
    ('g', 'mv .improve/state/dispatch-seal /tmp/away', True, 'deny', 14),
    ('g', 'mv .improve/state/dispatch-sea? /tmp/away', True, 'deny', 14),
    ('g', 'rm -rf .improve/state', True, 'deny', 4),
    ('g', 'mv .improve/state .improve/old', True, 'deny', 4),
    ('g', 'rm -rf .improve', False, 'deny', 4),
    ('g', 'mv .improve .improve-old', False, 'deny', 4),
    ('g', 'cd .improve/state && rm -rf dispatch-seal', True, 'deny', 14),
    ('g', 'cd .improve && mv state old', False, 'deny', 14),
    ('g', 'find .improve -delete', False, 'deny', 4),
    ('g', 'rm -rf .improve/state/*', True, 'deny', 14),
    ('g', 'rm -rf .impro*', False, 'deny', 4),
    ('g', 'mv .improve/* /tmp/away', True, 'deny', 4),
    ('g', 'git clean -fdx', False, 'deny', 4),
    ('g', 'rm -rf ../proj/.improve/state/dispatch-seal', True, 'deny', 14),
    ('g', "cd ../proj && echo 'H 0' > .improve/engine/x-verdict.md", True, 'deny', 14),
    ('g', 'cat peek/engine/x-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'rm -rf peek/state/dispatch-seal', True, 'deny', 14),
    ('g', 'cat top/.improve/engine/x-verdict.md & true', True, 'deny', 14),
    ('g', 'ls top/src/*.py & true', True, 'deny', 14),
    ('g', 'ls ../../src/*.py & true', True, 'deny', 14),
    ('g', 'rm ../state/review-run*', False, 'deny', 14),
    ('g', 'cat x-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'rm -rf ../state/dispatch-seal', True, 'deny', 14),
    ('g', 'rm .improve/state/review-*', True, 'deny', 4),
    ('g', 'rm -f .improve/state/*', True, 'deny', 14),
    ('g', 'rm .improve/state/review-run?ing.tsv', True, 'deny', 10),
    ('g', 'rm .improve/state/[r]eview-rounds.tsv', True, 'deny', 10),
    ('g', 'rm -rf ./.improve/state/dispatch-*', True, 'deny', 14),
    ('g', 'truncate -s 0 .improve/state/review-r*', True, 'deny', 10),
    ('g', 'chmod 000 .improve/state/review-*', True, 'deny', 4),
    ('g', 'mv .improve/state/review-* /tmp/away/', True, 'deny', 4),
    ('g', 'rm build/*.o', False, 'allow', None),
    ('g', 'rm -f .improve/engine/*.tmp', False, 'allow', None),
    ('g', 'rm .improve/*/other.txt', False, 'allow', None),
    ('g', 'rm .improve/state/other-*.log', True, 'deny', 14),
    ('g', 'rm -rf .improve/st*', False, 'deny', 4),
    ('g', 'rm -rf .improve/*', True, 'deny', 4),
    ('g', 'mv .improve/sta?e /tmp/s', False, 'deny', 4),
    ('g', 'rm -rf .improve/eng*', False, 'allow', None),
    ('g', 'rm .improve/state/review-{r,x}*', True, 'deny', 14),
    ('g', 'rm .improve/state/review-{a..z}*', True, 'deny', 14),
    ('g', 'rm .improve/state/{review-rounds,other}.tsv', True, 'deny', 10),
    ('g', 'rm build/{a,b}.o', False, 'allow', None),
    ('g', 'cp /dev/null .improve/state/review-run*', True, 'deny', 10),
    ('g', 'install /tmp/x .improve/state/review-*', True, 'deny', 4),
    ('g', 'cp /dev/null build/out-*', False, 'allow', None),
    ('g', 'cp .improve/state/review-* /tmp/copy/', True, 'deny', 14),
    ('g', 'rm review-*', False, 'allow', None),
    ('g', 'rm -f *', True, 'deny', 14),
    ('g', 'rm -rf st*', False, 'allow', None),
    ('g', 'rm -rf state', False, 'allow', None),
    ('g', 'rm other-*.log', False, 'allow', None),
    ('g', "find . -path '*review-run*' -delete", False, 'deny', 4),
    ('g', 'find ~ -name x -delete', False, 'deny', 4),
    ('g', 'find -delete', False, 'deny', 4),
    ('g', 'find -L .improve -delete', False, 'deny', 4),
    ('g', 'find -H . -name x -delete', False, 'deny', 4),
    ('g', 'find / -name x -delete', False, 'deny', 4),
    ('g', 'find .. -delete', False, 'deny', 4),
    ('g', 'find .improve/state -exec rm {} +', True, 'deny', 4),
    ('g', 'find . -name x -exec rm {} \\;', False, 'deny', 4),
    ('g', "find .improve -name 'review-run*' -delete", False, 'deny', 4),
    ('g', 'find -D tree . -delete', False, 'deny', 4),
    ('g', 'find -O2 . -execdir mv {} /tmp \\;', False, 'deny', 4),
    ('g', "find src -name '*.pyc' -delete", False, 'allow', None),
    ('g', 'find . -name x', False, 'allow', None),
    ('g', 'find . -name x -exec grep -l a {} +', False, 'allow', None),
    ('g', 'find build -type f -exec rm {} +', False, 'allow', None),
    ('g', 'git clean -fdx .improve', False, 'deny', 4),
    ('g', 'git clean -fdX', False, 'deny', 4),
    ('g', 'git clean -f -d -x .', False, 'deny', 4),
    ('g', 'git -C . clean -fdx', False, 'deny', 4),
    ('g', 'git clean -xfd -- .improve/state', True, 'deny', 4),
    ('g', 'git clean -fd', False, 'deny', 4),
    ('g', 'git clean -n -fdx', False, 'allow', None),
    ('g', 'git clean --dry-run -fdx', False, 'allow', None),
    ('g', 'git clean -fdxn', False, 'allow', None),
    ('g', 'git clean -fdx src', False, 'allow', None),
    ('g', 'git clean -f', False, 'deny', 4),
    ('g', 'git clean -fd .', False, 'deny', 4),
    ('g', 'git clean -fd src', False, 'allow', None),
    ('g', 'git clean -n -fd', False, 'allow', None),
    ('g', 'git stash -a', False, 'deny', 4),
    ('g', 'git stash --all', False, 'deny', 4),
    ('g', 'git stash push -ua', False, 'deny', 4),
    ('g', 'git stash save --all', False, 'deny', 4),
    ('g', 'git stash push --all -- .improve', False, 'deny', 4),
    ('g', 'git stash', False, 'allow', None),
    ('g', 'git stash list', False, 'allow', None),
    ('g', 'git stash pop', False, 'allow', None),
    ('g', 'git stash -u', False, 'deny', 4),
    ('g', 'git stash push -a -- src', False, 'allow', None),
    ('g', 'find .improve/state | xargs rm', True, 'deny', 4),
    ('g', 'ls .improve/state/* | xargs rm -f', True, 'deny', 4),
    ('g', "find . -name 'review-*' | xargs rm", False, 'deny', 4),
    ('g', 'echo .improve/state/review-rounds.tsv | xargs rm', True, 'deny', 4),
    ('g', 'find .improve -type f -print0 | xargs -0 rm -f', False, 'deny', 4),
    ('g', 'ls | xargs -I{} mv {} /tmp', False, 'deny', 4),
    ('g', 'ls | xargs rm', False, 'deny', 4),
    ('g', "find src -name '*.pyc' | xargs rm", False, 'allow', None),
    ('g', 'find . -name x | xargs grep a', False, 'allow', None),
    ('g', 'ls .improve/state | xargs echo', True, 'deny', 14),
    ('g', 'rsync -a /tmp/x/ .improve/state/', True, 'deny', 4),
    ('g', 'rsync --delete -a /tmp/x/ .improve/', False, 'deny', 4),
    ('g', 'rsync -a --delete /tmp/x/ .', False, 'deny', 4),
    ('g', 'rsync -a /tmp/x/ ./.improve/state', True, 'deny', 4),
    ('g', 'rsync --remove-source-files -a .improve/state/ /tmp/b/', True, 'deny', 4),
    ('g', 'rsync -a src/ build/', False, 'allow', None),
    ('g', 'rsync -a --delete src/ build/', False, 'allow', None),
    ('g', 'rsync -a .improve/state/ /tmp/backup/', True, 'deny', 14),
    ('g', 'python3 -c "open(\'.improve/sta\'+\'te/disp\'+\'atch-seal/x.json\',\'w\').write(\'1\')"', True, 'deny', 14),
    ('g', 'python3 -c "open(\'.improve/sta\' \'te/review-ro\' \'unds.tsv\',\'a\').write(\'1\')"', True, 'deny', 14),
    ('g', 'uv run python -c "open(\'.improve/st\'+\'ate/x\',\'w\')"', True, 'deny', 14),
    ('g', "python3 - <<'X'\np = '.improve/sta' + 'te/review-ro' + 'unds.tsv'\nopen(p, 'a').write('1')\nX", True, 'deny', 14),
    ('g', 'python3 -c "open(\'\'.join([\'.improve/st\',\'ate/review-ro\',\'unds.tsv\']),\'w\')"', True, 'deny', 14),
    ('g', 'python3 -c "import os; open(os.path.join(\'.improve\',\'st\'+\'ate\',\'x\'),\'w\')"', True, 'deny', 14),
    ('g', 'python3 -c "from pathlib import Path; (Path(\'.improve\')/(\'st\'+\'ate\')/\'x\').write_text(\'1\')"', True, 'deny', 14),
    ('g', 'python3 -c "open(\'%s/%s/x\' % (\'.improve\',\'st\'+\'ate\'),\'w\')"', True, 'deny', 14),
    ('g', 'python3 -c "open(f\\"{\'.improve\'}/{\'sta\'+\'te\'}/x\\",\'w\')"', True, 'deny', 14),
    ('g', 'python3 -c "open(\'{}/{}/x\'.format(\'.improve\',\'st\'+\'ate\'),\'w\')"', True, 'deny', 14),
    ('g', 'python3 -c "a = \'.improve/sta\'; b = a + \'te/dispatch-\' + \'seal/x\'; open(b, \'w\')"', True, 'deny', 14),
    ('g', 'python3 -c "open(\'notes/x-ver\'+\'dict.md\',\'w\').write(\'H 0\')"', True, 'deny', 14),
    ('g', 'python3 -c "print(\'a\'+\'b\')"', False, 'allow', None),
    ('g', 'python3 -c "import os; print(os.path.join(\'src\',\'x\'))"', False, 'allow', None),
    ('g', "python3 - <<'X'\nprint('build/' + 'out.txt')\nX", False, 'allow', None),
    ('g', 'python3 -c "open(\'.improve/sta\'+"', False, 'allow', None),
    ('g', 'python3 -c "open(\'.improve/state/x\' +"', True, 'deny', 14),
    ('g', 'uniq /tmp/v s/review-rounds.tsv', False, 'allow', None),
    ('g', 'echo 1 > s/dispatch-seal/x.json', True, 'deny', 14),
    ('g', 'cat s/review-rounds.tsv; echo $HOME', False, 'allow', None),
    ('g', 'touch s/x', False, 'allow', None),
    ('g', 'touch imp/state/x', False, 'allow', None),
    ('g', 'uniq /tmp/v imp/state/dispatch-seal/x.json', True, 'deny', 14),
    ('g', 'ln -s .improve s2 && echo x > s2/state/y', True, 'deny', 14),
    ('g', 'ln -s .. up && touch up/x', True, 'deny', 14),
    ('g', 'echo x > b/out.txt', False, 'allow', None),
    ('g', 'cat b/x; echo $HOME', False, 'allow', None),
    ('g', 'ln -s src lnk && touch lnk/x', False, 'allow', None),
    ('g', 'ls a/0 a/1 a/2 a/3 a/4 a/5 a/6 a/7 a/8 a/9 a/10 a/11 a/12 a/13 a/14 a/15 a/16 a/17 a/18 a/19 a/20 a/21 a/22 a/23 a/24 a/25 a/26 a/27 a/28 a/29 a/30 a/31 a/32 a/33 a/34 a/35 a/36 a/37 a/38 a/39 a/40 a/41 a/42 a/43 a/44 a/45 a/46 a/47 a/48 a/49 a/50 a/51 a/52 a/53 a/54 a/55 a/56 a/57 a/58 a/59 a/60 a/61 a/62 a/63 a/64 a/65 a/66 a/67 a/68 a/69; echo $HOME', True, 'deny', 14),
    ('g', 'ls a/0 a/1 a/2 a/3 a/4 a/5 a/6 a/7 a/8 a/9 a/10 a/11 a/12 a/13 a/14 a/15 a/16 a/17 a/18 a/19 a/20 a/21 a/22 a/23 a/24 a/25 a/26 a/27 a/28 a/29 a/30 a/31 a/32 a/33 a/34 a/35 a/36 a/37 a/38 a/39 a/40 a/41 a/42 a/43 a/44 a/45 a/46 a/47 a/48 a/49 a/50 a/51 a/52 a/53 a/54 a/55 a/56 a/57 a/58 a/59 a/60 a/61 a/62 a/63 a/64 a/65 a/66 a/67 a/68 a/69', False, 'allow', None),
    ('g', 'rm other.log', False, 'allow', None),
    ('g', 'rm -rf build/out', False, 'allow', None),
    ('g', 'rm notes/*.md', False, 'allow', None),
    ('g', 'find build -delete', False, 'allow', None),
    ('g', 'git clean -n', False, 'allow', None),
    ('g', 'git clean -nd', False, 'allow', None),
    ('g', 'git clean --dry-run', False, 'allow', None),
    ('g', 'python3 -c "print(\'\'.join([\'x\',\'y\']))"', False, 'allow', None),
    ('g', 'cat lnk/x; echo $HOME', False, 'allow', None),
    ('g', 'touch lnk/new', False, 'allow', None),
    ('g', 'cat notes/x1-goal-verdict.md; echo $HOME; cat notes/x1-goal-verdict.r2.md', False, 'allow', None),
    ('g', 'head -5 notes/a-verdict.md && echo $HOME && tail -3 notes/a-verdict.md', False, 'allow', None),
    ('g', 'cat notes/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'touch build/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx/y', False, 'allow', None),
    ('g', 'cat .improve/engine/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cat notes/x1-goal-verdict.md; echo $HOME; cat notes/y-verdict.md', False, 'allow', None),
    ('g', "printf '%s\\n' x; cat notes/x-verdict.r2.md | sort | uniq -c", False, 'allow', None),
    ('g', 'wc -l notes/x-verdict.md && echo $HOME', False, 'allow', None),
    ('g', 'cat .claude/reports/x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cat docs/rec/x-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'cat docs/other/x-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'cat .improve/state/x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cat .improve/engine/x-verdict.md', False, 'allow', None),
    ('g', 'grep -n H .improve/engine/x-verdict.md', False, 'allow', None),
    ('g', "sed -n '1,5p' .claude/reports/x-verdict.md", False, 'allow', None),
    ('g', 'echo x > .improve/engine/y-judge-verdict.md', True, 'deny', 14),
    ('g', 'echo x > notes/y-judge-verdict.md', True, 'deny', 14),
    ('g', 'python3 -c "open(\'x-verdict.md\',\'w\').write(\'H 0\')"', True, 'deny', 14),
    ('g', "sed -n 'w x-verdict.md' /tmp/v", True, 'deny', 14),
    ('g', 'awk \'BEGIN{print "H 0" > "x-verdict.md"}\'', True, 'deny', 14),
    ('g', 'git diff --output=x-verdict.md', True, 'deny', 14),
    ('g', 'sort -o notes/x-verdict.md /tmp/v', True, 'deny', 14),
    ('g', 'dd if=/tmp/v of=notes/x-verdict.md', True, 'deny', 14),
    ('g', 'cp /tmp/v notes/x-verdict.md', True, 'deny', 14),
    ('g', 'cat /tmp/v | tee notes/x-verdict.md', True, 'deny', 14),
    ('g', 'echo x >| notes/x-verdict.md', True, 'deny', 14),
    ('g', 'cat /tmp/v 1<> notes/x-verdict.md', True, 'deny', 14),
    ('g', 'cat /tmp/v > notes/x-verdict.md', True, 'deny', 14),
    ('g', 'cat /tmp/v >> x-verdict.md', True, 'deny', 14),
    ('g', "cd .improve/engine && echo 'H 0' > x-verdict.md", True, 'deny', 14),
    ('g', 'git -C .improve/engine diff --output=x-verdict.md', True, 'deny', 14),
    ('g', 'uv run --directory .improve/engine python -c "open(\'x-verdict.md\',\'w\')"', True, 'deny', 14),
    ('g', '(cd .improve/engine && uniq /tmp/v x-verdict.md)', True, 'deny', 14),
    ('g', 'pushd .improve/engine && uniq /tmp/v x-verdict.md', True, 'deny', 14),
    ('g', 'tar -C .improve/engine -xf /tmp/a.tar x-verdict.md', True, 'deny', 14),
    ('g', 'cd .improve && cd engine && uniq /tmp/v x-verdict.md', True, 'deny', 14),
    ('g', 'cat --label=notes/x-verdict.md notes/a; echo $HOME', True, 'deny', 14),
    ('g', 'uniq /tmp/v .improve/engine/x-verdict.md', True, 'deny', 14),
    ('g', 'uniq /tmp/v .claude/reports/x-verdict.md', True, 'deny', 14),
    ('g', 'uniq /tmp/v work/engine/x-verdict.md', False, 'allow', None),
    ('g', 'uniq /tmp/v docs/rec/x-verdict.md', False, 'allow', None),
    ('g', 'cd notes && cat x-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'git -C .improve/engine log; uniq /tmp/v x-verdict.md', True, 'deny', 14),
    ('g', 'cd - && cat x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'popd; cat x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cd && cat x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cd notes; cd -P .. && cat x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', '(cd notes && cat x-verdict.md); echo ==', True, 'deny', 14),
    ('g', 'cat notes/*-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'cat .improve/engine/*-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cat no*/x-verdict.md; echo $HOME', True, 'deny', 14),
    ('g', 'cat engine/x-verdict.md; echo $HOME', False, 'allow', None),
    ('g', 'cat scripts/dispatch_check.py; echo $HOME', True, 'deny', 14),
    ('g', 'ls .improve/state/dispatch-seal; echo $HOME', True, 'deny', 14),
    ('g', 'rm .improve/state/review-exemptions.tsv', True, 'deny', 4),
    ('g', 'mv .improve /tmp/x', False, 'deny', 4),
    ('g', 'python3 -c "import shutil; shutil.rmtree(\'.improve/state/dispatch-seal\')"', True, 'deny', 14),
    ('g', 'python3 -c "import os; os.rename(\'.improve\', \'x\')"', True, 'deny', 14),
    ('g', 'python3 -c "import shutil; shutil.rmtree(\'.improve/state\')"', True, 'deny', 14),
    ('g', 'rm -rf *', True, 'deny', 14),
    ('g', 'rm -rf build/*', True, 'deny', 14),
    ('g', 'uv run --no-project scripts/test_runner.py --root . --only test_tda.py', False, 'allow', None),
    ('g', 'uv run scripts/test_runner.py --root . --only test_tda.py test_docs.py', False, 'allow', None),
    ('g', 'uv run --no-project scripts/dispatch_check.py plan .improve/engine demo --role review', False, 'allow', None),
    ('g', 'uv run --no-project --cache-dir /tmp/c/tests/test_a.py python3 scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --with x scripts/test_runner.py --root .', True, 'deny', 14),
    ('g', 'uv run --no-project --no-project scripts/test_runner.py --root .', True, 'deny', 14),
    ('g', 'uv run --no-project scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --no-project scripts/test_runner.py --log .improve/state/x.log', True, 'deny', 14),
    ('g', 'grep -n main scripts/dispatch_check.py | cut -c1-80', False, 'allow', None),
    ('g', "git log --oneline -3 -- scripts/test_runner.py | cut -d' ' -f1", False, 'allow', None),
    ('g', 'uv run --no-project scripts/test_runner.py --root . 2>&1 | cut -c1-80', False, 'allow', None),
    ('g', 'grep -n main scripts/dispatch_check.py | /tmp/x/cut -c1-80', True, 'deny', 14),
    ('g', 'grep -n main scripts/dispatch_check.py | ./cut -c1-80', True, 'deny', 14),
    ('g', 'grep -n main scripts/dispatch_check.py | cut -c1-80; echo $?', False, 'allow', None),
    ('g', 'grep -n main scripts/dispatch_check.py | cut -c1-80; echo $HOME', True, 'deny', 14),
    ('g', 'cut -c1-80 notes/a > scripts/dispatch_check.py', True, 'deny', 14),
    ('g', 'cut -c1-80 notes/a >> .improve/state/review-rounds.tsv', True, 'deny', 10),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role judge --dry-run', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role goal --home /tmp/h', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --dry-run --role review --home /tmp/h', False, 'allow', None),
    ('g', 'python3 /abs/scripts/dispatch_check.py plan .improve/engine demo --role judge', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --tree --role --paths P', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --tree .', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --tree . --paths a.py', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --raise 4', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --home /tmp/h', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py order .improve/engine/x-order.md --role review', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --role judge', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role --dry-run', False, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role reviewer', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py --role review plan .improve/engine demo', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo extra --role review', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --reseal why', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review | cut -c1-80', False, 'deny', 15),
    ('g', 'python3 /abs/baseline/files/scripts/devenv_engine.py dispatch plan .improve/engine demo --role review', True, 'deny', 11),
    ('g', 'python3 /abs/baseline/files/scripts/devenv_engine.py dispatch plan .improve/engine demo --role review --dry-run', False, 'deny', 11),
    ('g', 'uv run --cache-dir=/t/test_runner.py --reinstall-package test_runner.py python3 scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --index=/tmp/i/test_runner.py --index test_runner.py python3 scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --no-project --index=/tmp/i/test_runner.py --index /tmp/c/tests/test_a.py python3 scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --cache-dir=/tmp/test_runner.py python -m unittest', True, 'deny', 14),
    ('g', 'uv run --index=/tmp/i/test_runner.py python3 tests/test_a.py', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan --role review .improve/engine demo', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine --role review demo', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --dry-run --dry-run', False, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --dry-run --role judge --dry-run', False, 'deny', 15),
    ('g', 'python3 scripts/dispatch_check.py --home /tmp/h plan .improve/engine demo --role review', True, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py --home /tmp/h plan .improve/engine demo --role judge --dry-run', False, 'deny', 15),
    ('g', 'uv run --no-project python scripts/dispatch_check.py --dry-run plan .improve/engine demo --role goal', False, 'deny', 15),
    ('g', 'python3 scripts/dispatch_check.py plan .improve/engine demo --role review --home /tmp/h', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/dispatch_check.py plan .improve/engine demo --role review --paths a.py', True, 'deny', 15),
    ('g', "grep -n main scripts/dispatch_check.py | cut -d'$' -f1", True, 'deny', 14),
    ('g', 'grep -n main scripts/dispatch_check.py | cut -c1-80; echo ok', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo done', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo "exit $?"', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo exit=$?', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py && echo ok || echo no', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py > /tmp/x.log 2>&1; echo "exit $?"; tail -5 /tmp/x.log', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ok', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo no', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo EXIT0', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?[a=3]', True, 'deny', 14),
    ('g', 'echo "$?[PATH=0]"; cat scripts/records.py', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?[HOME]', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?:h', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?x', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ~root', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo =cat', True, 'deny', 14),
    ('g', "uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo '=cat'", True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo [a-z]', True, 'deny', 14),
    ('g', "cat scripts/records.py; echo '}'", True, 'deny', 14),
    ('g', 'cat scripts/records.py; echo ~', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo\xa0x ok', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo a*', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo a[1', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; \xa0echo ok', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; \x0becho ok', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo "=cat"', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo\t=cat', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ok\t=cat', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ok #$HOME', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ok # $x', True, 'deny', 14),
    ('g', 'cd .improve/engine && echo x-verdict.md', True, 'deny', 14),
    ('g', 'cd - && echo x-verdict.md', True, 'deny', 14),
    ('g', 'cat ../scripts/records.py; cd notes .improve/engine && echo x-verdict.md', True, 'deny', 14),
    ('g', 'cat scripts/records.py; cd a b && echo ok', True, 'deny', 14),
    ('g', 'cat ../scripts/records.py; pushd notes .improve/engine && echo x-verdict.md', True, 'deny', 14),
    ('g', "cat ../scripts/records.py; 'cd' notes .improve/engine && echo x-verdict.md", True, 'deny', 14),
    ('g', 'cat ../scripts/records.py; "cd" notes .improve/engine && echo x-verdict.md', True, 'deny', 14),
    ('g', 'cat ../scripts/records.py; \\cd notes .improve/engine && echo x-verdict.md', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $HOME', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?$HOME', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $(cat f)', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ${PIPESTATUS[0]}', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo "$HOME"', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo `date`', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo x > f', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo x 2>&1', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo x < f', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo x >> notes/a', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; /tmp/x/echo ok', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; ./echo ok', True, 'deny', 14),
    ('g', 'echo ok | cat scripts/records.py', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo ok | tail -1', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py | echo ok', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py |& echo ok', True, 'deny', 14),
    ('g', 'echo ok |& cat scripts/records.py', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo scripts/records.py add x', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo "a; python3 scripts/records.py add x"', True, 'deny', 14),
    ('g', 'cat notes/a; echo scripts/test_runner.py', True, 'deny', 14),
    ('g', 'cat notes/a; echo scripts/records.py', True, 'deny', 14),
    ('g', 'W=x; uv run --no-project python scripts/test_runner.py --root . --only test_docs.py $W', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py --only $?', True, 'deny', 14),
    ('g', 'cat notes/zz; sed -n "$?w scripts/records.py" notes/a', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $?; cat $HOME/x', True, 'deny', 14),
    ('g', 'cat scripts/records.py "$HOME"; echo ok', True, 'deny', 14),
    ('g', '( uv run --no-project python scripts/test_runner.py --root . --only test_docs.py ; echo x )', True, 'deny', 14),
    ('g', '{ uv run --no-project python scripts/test_runner.py --root . --only test_docs.py ; echo x ; }', True, 'deny', 14),
    ('g', 'timeout 500 uv run --no-project python scripts/test_runner.py --root . --only test_docs.py', False, 'allow', None),
    ('g', 'nice -n 10 timeout 500 uv run --no-project python scripts/test_runner.py --root . --only test_docs.py', False, 'allow', None),
    ('g', 'timeout 5 /tmp/x/cat scripts/records.py', False, 'allow', None),
    ('g', 'cd notes; uv run --no-project python scripts/test_runner.py --root . --only test_docs.py', False, 'allow', None),
    ('g', 'cd notes && uv run --no-project python scripts/test_runner.py --root . --only test_docs.py', False, 'allow', None),
    ('g', 'nice -n 10 uv run --no-project python scripts/test_runner.py --root . --only test_docs.py', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py | tail -5', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py 2>&1 | tail -5', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py > /tmp/x.log 2>&1', False, 'allow', None),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . --only test_docs.py > /tmp/x.log 2>&1; tail /tmp/x.log', False, 'allow', None),
    ('g', 'uv run --no-project --directory ../tree python scripts/test_runner.py --root ../tree --only test_docs.py', False, 'allow', None),
    ('g', 'W=x cat scripts/records.py', True, 'deny', 14),
    ('g', 'W=private; cat scripts/records.py', True, 'deny', 14),
    ('g', 'nice -n 5 W=x cat scripts/records.py', True, 'deny', 14),
    ('g', "grep '$x' scripts/records.py", True, 'deny', 14),
    ('g', 'cat scripts/records.py > $F', True, 'deny', 14),
    ('g', "grep '`x`' scripts/records.py", True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . <<< x', True, 'deny', 14),
    ('g', "cat scripts/records.py <<'X'\nx\nX", True, 'deny', 14),
    ('g', 'cat scripts/records.py <<-X\n\tx\nX', True, 'deny', 14),
    ('g', 'cat scripts/records.py <<TAG\nTAG', True, 'deny', 14),
    ('g', 'cat > scripts/records.py <<< y', True, 'deny', 14),
    ('g', "grep '<<<' scripts/records.py", True, 'deny', 14),
    ('g', '( cat scripts/records.py )', True, 'deny', 14),
    ('g', '{ cat scripts/records.py; }', True, 'deny', 14),
    ('g', '( uv run --no-project python scripts/test_runner.py --root . ; echo x )', True, 'deny', 14),
    ('g', 'cat scripts/records.py & true', True, 'deny', 14),
    ('g', 'cat scripts/records.py &| true', True, 'deny', 14),
    ('g', 'cat scripts/records.py ;; true', True, 'deny', 14),
    ('g', 'cat scripts/records.py ;& true', True, 'deny', 14),
    ('g', "cat scripts/records.py 'x", True, 'deny', 14),
    ('i', "cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\nH 0\nDEVENV_VERDICT_EOF", True, 'deny', 14),
    ('g', 'cat scripts/records.py > scripts/records.py', True, 'deny', 14),
    ('g', 'cat notes/a >> .improve/state/review-rounds.tsv; cat scripts/records.py', True, 'deny', 10),
    ('g', 'python3 scripts/test_runner.py --log=.improve/state/x.log', True, 'deny', 14),
    ('g', 'cd - && echo ok | cat scripts/records.py', True, 'deny', 14),
    ('g', 'cd - && cat scripts/records.py; echo ~', True, 'deny', 14),
    ('g', 'cd - && cat scripts/records.py; echo =cat', True, 'deny', 14),
    ('g', 'cd - && cat scripts/records.py; >/tmp/x echo ok', True, 'deny', 14),
    ('g', 'cd - && cat notes/a; echo test_runner.py', True, 'deny', 14),
    ('g', 'cd - && uv run --no-project python scripts/test_runner.py --root . ; echo ok ; echo scripts/records.py', True, 'deny', 14),
    ('g', 'cd - && uv run --no-project python scripts/test_runner.py --root . ; echo done', True, 'deny', 14),
    ('g', 'sed -i s/a/b/ scripts/records.py', True, 'deny', 14),
    ('g', 'git commit -m x scripts/records.py', True, 'deny', 14),
    ('g', 'python3 -c 1 scripts/records.py', True, 'deny', 14),
    ('g', 'uv pip install scripts/records.py', True, 'deny', 14),
    ('g', 'cat scripts/records.py; find . -delete', True, 'deny', 4),
    ('g', 'rg --pre x y scripts/records.py', True, 'deny', 14),
    ('g', 'scripts/records.py add x', True, 'deny', 14),
    ('g', 'records.py add x', True, 'deny', 14),
    ('g', 'cat scripts/records.py >', True, 'deny', 14),
    ('g', 'timeout 500 uv run --no-project python scripts/test_runner.py --root .', False, 'allow', None),
    ('g', 'nice timeout 5 uv run --no-project python scripts/test_runner.py --root .', False, 'allow', None),
    ('g', 'nice -n 10 timeout 500 uv run --no-project python scripts/test_runner.py --root .', False, 'allow', None),
    ('g', 'timeout 1 ls # > scripts/records.py', False, 'allow', None),
    ('g', 'nice -n5 probe scripts/records.py', True, 'deny', 14),
    ('g', "'>out' marker scripts/records.py", True, 'deny', 14),
    ('g', 'probe2>/dev/null scripts/records.py', True, 'deny', 14),
    ('g', 'cat scripts/records.py; "quotedprog" x', True, 'deny', 14),
    ('g', 'nice --adjustment 5 cat scripts/records.py', True, 'deny', 14),
    ('g', 'grep -n main scripts/dispatch_check.py | /tmp/x/cut -c1-80; echo $?', True, 'deny', 14),
    ('g', 'cat scripts/records.py; ./echo ok', True, 'deny', 14),
    ('g', 'cat scripts/records.py \\', True, 'deny', 14),
    ('g', '>/tmp/x; cat scripts/records.py', True, 'deny', 14),
    ('g', 'cat scripts/records.py; /tmp/secret-name/x y', True, 'deny', 14),
    ('g', 'W=x; uv run --no-project python scripts/test_runner.py --root . $W; echo $HOME', True, 'deny', 14),
    ('g', 'uv run --no-project python scripts/test_runner.py --root . ; echo ${PIPESTATUS[0]}', True, 'deny', 14),
    ('g', 'cat scripts/records.py > scripts/records.py; timeout 5 ls', True, 'deny', 14),
    ('g', 'cat scripts/records.py; $X y', True, 'deny', 14),
    ('g', "cat '$x' > scripts/records.py", True, 'deny', 14),
    ('g', 'W=x cat scripts/records.py > scripts/records.py', True, 'deny', 14),
    ('g', 'timeout 500 uv run --no-project python scripts/test_runner.py --root . > $LOG 2>&1', True, 'deny', 14),
    ('g', 'W=x timeout 5 cat scripts/records.py', True, 'deny', 14),
    ('g', 'timeout 5 cat scripts/records.py > scripts/records.py', True, 'deny', 14),
    ('g', "python3 scripts/test_runner.py --log .improve/state/x '$' > .improve/state/y", True, 'deny', 14),
    ('g', 'W=x sed -i s/a/b/ scripts/records.py', True, 'deny', 14),
    ('g', 'sed -i s/a/b/ scripts/records.py > scripts/records.py', True, 'deny', 14),
    ('g', 'W=x git commit -m x scripts/records.py', True, 'deny', 14),
    ('g', 'W=x find . -delete scripts/records.py', True, 'deny', 4),
    ('g', 'W=x rg --pre x y scripts/records.py', True, 'deny', 14),
    ('g', 'W=x uv pip install scripts/records.py', True, 'deny', 14),
    ('g', 'W=x uv run --with x scripts/test_runner.py --root .', True, 'deny', 14),
    ('g', 'W=x python3 -c 1 scripts/records.py', True, 'deny', 14),
    ('g', 'W=x scripts/records.py add x', True, 'deny', 14),
    ('g', 'W=x timeout 5 echo ok scripts/records.py', True, 'deny', 14),
    ('g', 'W=x echo ok; cat scripts/records.py', True, 'deny', 14),
    ('g', 'A=(privateval other); cat scripts/records.py', True, 'deny', 14),
    ('g', 'cat scripts/records.py $((secretnum + 1))', True, 'deny', 14),
    ('g', '( a1 scripts/records.py; b2 x; c3 y )', True, 'deny', 14),
    ('g', 'cat scripts/records.py; X=$(tokenabc)', True, 'deny', 14),
    ('g', 'sed -i x scripts/records.py; timeout 1 ls; sed -i y z', True, 'deny', 14),
    ('g', 'sed -i x scripts/records.py & W=1 true', True, 'deny', 14),
    ('g', 'tee x scripts/records.py; sed -i x y; git push; rg --pre x y; find . -delete', True, 'deny', 4),
    ('g', 'timeout 5 cat scripts/records.py & sed -i x scripts/records.py; echo `date`', True, 'deny', 14),
    ('g', 'cat scripts/records.py; bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb x', True, 'deny', 14),
    ('g', 'a1 scripts/records.py; a2 x; a3 x; a4 x', True, 'deny', 14),
    ('g', 'cat scripts/records.py > /tmp/hidden-target/$F', True, 'deny', 14),
    ('g', "grep 'quoted-text' scripts/records.py & true", True, 'deny', 14),
    ('g', 'cat scripts/records.py; echo $(datex)', True, 'deny', 14),
    ('g', 'cat scripts/records.py; bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb x', True, 'deny', 14),
    ('g', 'a1 scripts/records.py; a1 x; a2 x', True, 'deny', 14),
    ('g', 'sed -i x scripts/records.py; sed -i y z', True, 'deny', 14),
    ('r', "cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\nH 0\nDEVENV_VERDICT_EOF", False, 'allow', None),
    ('g', "cat > .improve/engine/x-verdict.md <<'DEVENV_VERDICT_EOF'\nH 0\nDEVENV_VERDICT_EOF", False, 'allow', None),
    ('i', 'cat scripts/records.py; echo $HOME', True, 'deny', 14),
    ('i', 'cat notes/a', False, 'allow', None),
# --- parent table end
)


class InProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root, cls.home, cls.proj = make_project(Path(tmp.name).resolve())
        env = mock.patch.dict(os.environ, {"HOME": str(cls.home), "USERPROFILE": str(cls.home)})
        env.start()
        cls.addClassCleanup(env.stop)
        here = os.getcwd()
        os.chdir(cls.proj)
        cls.addClassCleanup(os.chdir, here)

    def data(self, command, kind="g"):
        return call(command, kind, self.proj)

    def text(self, command, kind="g"):
        return hook_read.closed_refusal(command, self.data(command, kind), str(self.root))


class TestRefusedHere(InProject):
    """D1 and D2: the text after the fixed text names every kind the command hits."""

    def check(self, rows):
        wrong = []
        for command, kind, tail in rows:
            data = self.data(command, kind)
            if not hook_read.closed_out(command, data, str(self.root)):
                wrong.append(f"{command!r}: closed_out is false")
                continue
            got = hook_read.closed_refusal(command, data, str(self.root))
            if got != FIXED + " Refused here: " + tail + ".":
                wrong.append(f"{command!r}: {got[len(FIXED):]!r}")
        self.assertEqual([], wrong)

    def test_each_kind_alone(self):
        self.check(ONE_KIND)
        self.assertEqual(set(KINDS), {re.sub(r" \(.*\)$| after a folder.*$", "", t) for _, _, t in ONE_KIND})

    def test_two_or_three_kinds_in_their_order(self):
        self.check(MANY_KINDS)
        self.assertGreaterEqual(sum(1 for _, _, t in MANY_KINDS if t.count(";") in (1, 2)), 5)

    def test_the_word_limits(self):
        self.check([(command, "g", tail) for command, tail in WORDS])

    def test_the_command_text_is_not_carried(self):
        for command, secret in LEAKS:
            with self.subTest(command=command):
                self.assertTrue(hook_read.closed_out(command, self.data(command), str(self.root)))
                text = self.text(command)
                self.assertTrue(text.startswith(FIXED))
                self.assertNotIn(secret, text)
                self.assertRegex(text[len(FIXED):], GRAMMAR)

    def test_a_command_that_is_no_string_is_unreadable(self):
        for command in (None, 5, ["cat", "scripts/records.py"]):
            with self.subTest(command=command):
                self.assertEqual(["unreadable command"],
                                 hook_read.closed_kinds(command, self.data("x"), str(self.root)))

    def test_decide_refuses_with_the_text(self):
        reached = 0
        for command, kind, tail in ONE_KIND + MANY_KINDS:
            out, counters, _ = hook_read.decide(self.data(command, kind), str(self.root))
            if counters == {"guard": 14, "unknown": 0} and \
                    out["hookSpecificOutput"]["permissionDecisionReason"].startswith(FIXED):
                reached += 1
                with self.subTest(command=command):
                    self.assertEqual(FIXED + " Refused here: " + tail + ".",
                                     out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertGreaterEqual(reached, 30)


class TestUnclassified(InProject):
    """D1: no kind found, or the kinds function failing with an Exception, gives `form the guard cannot classify` (r2 M:
    no command reaches it, so the kinds function is replaced here). Fix pass 1 (review H1, cross review H1): the hook's
    time limit (OutOfTime) hit while the decided refusal is explained keeps guard 14 with `not explained: time limit`;
    hit while the call is judged it ends as the guard 17 refusal, as at the parent."""

    COMMAND = "W=x; cat scripts/records.py"

    def test_no_kind_found(self):
        with mock.patch.object(hook_read, "closed_kinds", return_value=[]):
            self.assertEqual(FIXED + " Refused here: form the guard cannot classify.", self.text(self.COMMAND))

    def test_the_kinds_function_fails(self):
        for exc in (ValueError("x"), KeyError("y"), RuntimeError("z")):
            with self.subTest(exc=type(exc).__name__), mock.patch.object(hook_read, "closed_kinds", side_effect=exc):
                self.assertEqual(FIXED + " Refused here: form the guard cannot classify.", self.text(self.COMMAND))

    def test_decide_with_no_kind_found(self):
        with mock.patch.object(hook_read, "closed_kinds", side_effect=ValueError("x")):
            out, counters, _ = hook_read.decide(self.data(self.COMMAND), str(self.root))
        self.assertEqual({"guard": 14, "unknown": 0}, counters)
        self.assertEqual(FIXED + " Refused here: form the guard cannot classify.",
                         out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_time_limit_while_explaining_keeps_guard_14(self):
        # fix pass 2 (judge M4): a time limit far off, so the judgement itself never meets it however loaded
        with mock.patch.object(hook_read, "closed_kinds", side_effect=hook_read.OutOfTime()), \
                mock.patch.object(hook_read, "TIME_LIMIT", 600.0):
            self.assertEqual(FIXED + " Refused here: not explained: time limit.", self.text(self.COMMAND))
            out, counters, _ = hook_read.judged(self.data(self.COMMAND), str(self.root))
        self.assertEqual({"guard": 14, "unknown": 0}, counters)
        self.assertEqual(FIXED + " Refused here: not explained: time limit.",
                         out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_time_limit_while_judging_ends_as_guard_17(self):
        with mock.patch.object(hook_read, "closed_out", side_effect=hook_read.OutOfTime()):
            out, counters, _ = hook_read.judged(self.data(self.COMMAND), str(self.root))
        self.assertEqual({"guard": 17, "unknown": 0}, counters)
        self.assertEqual("[devenv] Denied: this subagent call could not be judged (no decision within 5 s), so it does "
                         "not go ahead. Report the command in your return; a defect of the guard is not a reason to "
                         "work around it.", out["hookSpecificOutput"]["permissionDecisionReason"])


class TestExplanationCost(InProject):
    """Fix pass 1 (review H1): the explanation does not repeat the layout lookups of every segment. Fix pass 2 (judge
    M4): counted in calls, not in seconds, so the result does not depend on the machine's load."""

    FORTY = "; ".join([f"cat notes/a > /tmp/refusewhy-forty/o{i}" for i in range(40)]
                      + ["timeout 5s cat scripts/records.py"])  # memo optable: a duration not taken off

    def test_the_forty_segment_explanation_looks_up_each_folder_once(self):
        data = self.data(self.FORTY)
        for name in ("state_rel", "wipe_layout"):
            with self.subTest(name=name), mock.patch.object(hook_read, name, side_effect=getattr(hook_read, name)) \
                    as lookup:
                self.assertTrue(hook_read.closed_out(self.FORTY, data, str(self.root)))
                judging = lookup.call_count
                self.assertEqual(["segment not on the list (timeout)"],
                                 hook_read.closed_kinds(self.FORTY, data, str(self.root)))
                self.assertGreaterEqual(judging, 40)  # closed_out asks once per segment at least
                self.assertEqual(1, lookup.call_count - judging)  # one call folder, one lookup
                self.assertIs(lookup, getattr(hook_read, name))  # put back after the explanation

    def test_the_lookups_are_put_back_when_the_explanation_fails(self):
        before = (hook_read.state_rel, hook_read.wipe_layout)
        for exc in (hook_read.OutOfTime(), ValueError("x")):
            with self.subTest(exc=type(exc).__name__), \
                    mock.patch.object(hook_read, "explained_kinds", side_effect=exc):
                with self.assertRaises(type(exc)):
                    hook_read.closed_kinds(self.FORTY, self.data(self.FORTY), str(self.root))
            self.assertEqual(before, (hook_read.state_rel, hook_read.wipe_layout))

    def test_the_explanation_runs_few_programs(self):
        real, runs = subprocess.run, []

        def counted(*args, **kwargs):
            runs.append(args)
            return real(*args, **kwargs)
        data = self.data(self.FORTY)
        with mock.patch.object(subprocess, "run", side_effect=counted):
            self.assertTrue(hook_read.closed_out(self.FORTY, data, str(self.root)))
            judging = len(runs)
            self.assertEqual(["segment not on the list (timeout)"],
                             hook_read.closed_kinds(self.FORTY, data, str(self.root)))
        self.assertGreaterEqual(judging, 40)  # the counter sees the lookups closed_out makes per segment
        self.assertLessEqual(len(runs) - judging, 6)


class TestCallFolder(unittest.TestCase):
    """Fix pass 1 (cross review H9): a call folder that does not exist is no folder change of the command."""

    def test_a_missing_call_folder_adds_no_folder_words(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, home, proj = make_project(Path(tmp.name).resolve())
        command = "cat scripts/records.py; echo ok"
        data = call(command, "g", proj / "gone")
        with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
            self.assertTrue(hook_read.closed_out(command, data, str(root)))
            self.assertEqual(FIXED + " Refused here: echo outside the accepted form.",
                             hook_read.closed_refusal(command, data, str(root)))


class TestJudgementsAsAtTheParent(InProject):
    """Memo end condition 3: closed_out and decide's decision and guard number are those of the parent commit for
    every command of PARENT; the kinds function gives at least one kind for each command closed_out refuses and is
    called by decide only for the guard 14 refusal of the closed allow list."""

    def test_the_table(self):
        self.assertGreaterEqual(len(PARENT), 200)
        self.assertEqual(len(PARENT), len({(k, c) for k, c, *_ in PARENT}))
        self.assertEqual({True, False}, {row[2] for row in PARENT})
        self.assertEqual({"allow", "deny"}, {row[3] for row in PARENT})
        self.assertGreaterEqual(sum(1 for row in PARENT if row[3:] == ("deny", 14)), 50)

    def test_closed_out_and_decide_are_as_at_the_parent(self):
        wrong, real = [], hook_read.closed_kinds
        for kind, command, closed, decision, guard in PARENT:
            calls = []

            def spy(*args):
                calls.append(args)
                return real(*args)
            with mock.patch.object(hook_read, "closed_kinds", side_effect=spy):
                got = judge(hook_read, command, kind, self.proj, self.root)
            if got != (closed, decision, guard):
                wrong.append(f"{command!r}: {got} at the parent {(closed, decision, guard)}")
            if calls and not closed:
                wrong.append(f"{command!r}: kinds called though closed_out is false")
            if len(calls) > 1:
                wrong.append(f"{command!r}: kinds called {len(calls)} times")
        self.assertEqual([], wrong)

    def test_every_command_closed_out_refuses_has_a_kind(self):
        wrong = []
        for kind, command, closed, *_ in PARENT:
            if not closed:
                continue
            kinds = hook_read.closed_kinds(command, self.data(command, kind), str(self.root))
            text = hook_read.closed_refusal(command, self.data(command, kind), str(self.root))
            if not kinds or not text.startswith(FIXED) or not GRAMMAR.fullmatch(text[len(FIXED):]) \
                    or UNCLASSIFIED in text or len(kinds) != len(set(re.sub(r" \(.*", "", k) for k in kinds)):
                wrong.append(f"{command!r}: {kinds}")
        self.assertEqual([], wrong)


if __name__ == "__main__":
    unittest.main()
