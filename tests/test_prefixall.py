"""Tests for memo prefixall-u1 of scripts/hook_read.py: the removal guard (state_wipe, guards 4, 10 and 14) judges a
command behind wrappers the shared reading is sure of (`timeout <time>`, `sudo -u X`, `env -u X`, `exec -a X`,
`doas`, `nice` and the others of SH_WRAPPERS) as the same command without them. When the old reading gives 0,
state_wipe reads once more without_data of the text without_wrappers makes of the call's own text (fix pass 1): that
text with every wrapper word (the wrapper, its options and their values) cut out at its own place, `xargs` and its
options kept, every other character as it was, the wrappers read by the shared reading evidence_hit already holds.
No such text for a command read again from a text handed to a shell, a call the reading does not know, a command
with a folder change (`env -C`, `sudo -D`), `env -S` or `doas -C`, a head the reading is not sure of (an option or a
time outside its table) and a command with no command word.

TestWithoutWrappers holds the stripped text table (memo C1), written out by hand from the memo's rule. ROWS is the
property table (memo C2 to C4): its expected values were computed once from the hook_read.py of the parent commit
64f85c4 in a project made by make_project() (rule 1: the parent's value for the command when the parent's state_wipe
of without_data(command) is not 0 or there is no stripped text; rule 2: else state_wipe is the parent's value for
the stripped text and, when that is not 0, the judgement is the parent's for the stripped text, when it is 0 the
parent's for the command; rule 2 holds when no guard evidence_hit runs before state_wipe answers the command, and the
group `early` holds a row where one does (guard 10 on `time -p cat`), its judgement the parent's for the command; the parent's value for the stripped text is its state_wipe of without_data(stripped text)).
The stripped text column was made from the call's own text by a reading written apart from without_wrappers.

Every test calls the functions in this process, in a temporary git repository with `.improve/state/dispatch-seal`,
HOME pointed at a temporary folder and the process in the repository's folder. Only made-up paths are used. No
command of these tables is run. This module imports no other test module.
"""
import importlib.util
import io
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_prefixall", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
AGENT, SESSION = "a0123456789abcdef", "00000000-0000-4000-8000-000000000001"


def make_project(top):
    """A git repository under `top` with the seal folder, the review tables and notes/a; returns (root, home, proj)."""
    root, home, proj = top / "root", top / "home", top / "proj"
    for d in (root / "agents", home, proj):
        d.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    state = proj / ".improve" / "state"
    for d in (state / "dispatch-seal", proj / ".improve" / "engine", proj / "notes", proj / "src", proj / "build",
              proj / "scripts"):
        d.mkdir(parents=True)
    (state / "review-rounds.tsv").write_text("k\t1\n", encoding="utf-8")
    (state / "review-exemptions.tsv").write_text("", encoding="utf-8")
    (proj / "notes" / "a").write_text("a\n", encoding="utf-8")
    return root, home, proj


# (the call's own text, the text without_wrappers makes of it or None), memo C1 (fix pass 1: the call's own text)
STRIPPED = (
    ("printf ok", None),  # no wrapper
    ("find .improve -delete", None),
    ("sudo printf ok", "printf ok"),
    ("sudo -n printf ok", "printf ok"),  # an option with no value
    ("sudo -u me printf ok", "printf ok"),  # an option with a value
    ("sudo -ume printf ok", "printf ok"),
    ("sudo -P -u me find .improve -delete", "find .improve -delete"),  # capital options
    ("sudo -E printf ok", "printf ok"),
    ("sudo --user=me printf ok", "printf ok"),  # the `=` form
    ("sudo -u me -- printf ok", "printf ok"),
    ("sudo --zz printf ok", None),  # an option outside the table
    ("sudo sudo -u me printf ok", "printf ok"),  # the same wrapper twice
    ("sudo -D /tmp printf ok", None),  # a folder change
    ("sudo --chdir=/tmp printf ok", None),
    ('sudo -u "me" printf ok', "printf ok"),
    ("command printf ok", "printf ok"),
    ("command -p printf ok", "printf ok"),
    ("command -v printf", None),
    ("builtin printf ok", "printf ok"),
    ("nohup printf ok", "printf ok"),
    ("exec printf ok", "printf ok"),
    ("exec -a n printf ok", "printf ok"),
    ("exec -cl printf ok", "printf ok"),
    ("env printf ok", "printf ok"),
    ("env -i printf ok", "printf ok"),
    ("env -u X printf ok", "printf ok"),
    ("env --unset=X printf ok", "printf ok"),
    ("env X=1 printf ok", "X=1 printf ok"),  # an assignment is no wrapper word
    ("env -C /tmp rm -rf .impro?e", None),
    ("env -S 'printf ok'", None),
    ("env -S'printf ok'", None),
    ("env --split-string='printf ok'", None),
    ("timeout 5 env -S 'find .improve -delete'", None),
    ("env -P /bin printf ok", None),  # no command word
    ("time printf ok", "printf ok"),
    ("time -p printf ok", "printf ok"),
    ("noglob printf ok", "printf ok"),
    ("nocorrect printf ok", "printf ok"),
    ("nice printf ok", "printf ok"),
    ("nice -n 5 printf ok", "printf ok"),
    ("nice -5 printf ok", "printf ok"),
    ("nice --adjustment=5 printf ok", "printf ok"),
    ("nice -x printf ok", None),
    ("timeout 5 printf ok", "printf ok"),
    ("timeout 5s printf ok", "printf ok"),
    ("timeout 2.5 printf ok", "printf ok"),
    ("timeout -s KILL 5 printf ok", "printf ok"),
    ("timeout --signal=KILL 5 printf ok", "printf ok"),
    ("timeout -k5 5 printf ok", "printf ok"),
    ("timeout --preserve-status 5 printf ok", "printf ok"),
    ("timeout --sig KILL 5 find .improve -delete", None),  # an option outside the table
    ("timeout -z 5 printf ok", None),
    ("timeout 5. printf ok", None),  # a time outside the table
    ("timeout 1m30s printf ok", None),
    ("timeout 0x5 git clean -fdx", None),
    ("timeout 5 timeout 6 printf ok", "printf ok"),
    ("timeout </dev/null 5 printf ok", "</dev/null printf ok"),  # each word at its own place
    ("timeout 5", None),
    ("doas printf ok", "printf ok"),
    ("doas -n printf ok", "printf ok"),
    ("doas -u me printf ok", "printf ok"),
    ("doas -C conf git clean -fdx", None),  # checks the configuration, runs nothing
    ("doas -nC conf git clean -fdx", None),
    ("xargs printf ok", None),  # xargs and its options stay
    ("xargs -n 1 printf ok", None),
    ("xargs -I env printf ok", None),
    ("timeout 5 xargs -n 1 printf ok", "xargs -n 1 printf ok"),
    ("echo .improve | timeout 5 xargs rm -rf", "echo .improve | xargs rm -rf"),
    ("xargs timeout 5 printf ok", "xargs printf ok"),
    ("xargs -I {} timeout 5 printf {}", "xargs -I {} printf {}"),
    ("xargs -0rn 1 sudo printf ok", "xargs -0rn 1 printf ok"),
    ('xargs -I "$(timeout 5 printf TOKEN)" printf ok', 'xargs -I "$( printf TOKEN)" printf ok'),
    ("stdbuf -oL printf ok", None),  # names not in the table
    ("caffeinate -i printf ok", None),
    ("gtimeout 5 printf ok", None),
    ("sudo -u me timeout 5 printf ok", "printf ok"),  # two wrappers
    ("nice -n 5 timeout 5 git clean -fdx", "git clean -fdx"),
    ("sudo -u me X=1 timeout 5 printf ok", "X=1 printf ok"),
    ("FOO=1 timeout 5 rm -rf .impro?e", "FOO=1 rm -rf .impro?e"),
    ("timeout --sig KILL 5 sudo -u me find .improve -delete", None),
    ("printf ok | timeout 5 grep ok", "printf ok | grep ok"),  # the second part of a pipe
    ("timeout 5 printf ok | sudo grep ok", "printf ok | grep ok"),
    ("timeout 5 printf a; sudo printf b", "printf a; printf b"),
    ("timeout --sig KILL 5 printf a; timeout 5 printf b", "timeout --sig KILL 5 printf a; printf b"),
    ('timeout 5 grep -rn "git clean" .', 'grep -rn "git clean" .'),  # quoted arguments
    ("sudo -u me grep -rn 'find . -delete' scripts", "grep -rn 'find . -delete' scripts"),
    ('printf "$(timeout 5 printf x)"', 'printf "$( printf x)"'),  # a substitution
    # fix pass 3: a substitution in a wrapper word to cut, no cut for that command; its inner command's wrappers are cut
    ('sudo -u "$(timeout 5 id -un)" printf ok', 'sudo -u "$( id -un)" printf ok'),
    ('sudo -u "$(timeout 5 git clean -fdx)" ls', 'sudo -u "$( git clean -fdx)" ls'),
    ('sudo -u "`timeout 5 git clean -fdx`" ls', 'sudo -u "` git clean -fdx`" ls'),
    ("sudo -u $(timeout 5 git clean -fdx) ls", "sudo -u $( git clean -fdx) ls"),
    ('sudo -u "$(whoami)" find .improve -delete', None),
    ('env -u "$(whoami)" -i printf ok', None),
    ('sudo -u "x$(whoami)" find .improve -delete', None),
    ('sudo -u "$(whoami)x" find .improve -delete', None),
    ('ls | sudo -u "$(whoami)" xargs rm -f', None),
    ('sudo -u "$(sudo -u "$(whoami)" id -un)" find .improve -delete', None),
    ('sudo -u "$(sudo -u "$(whoami)" timeout 5 git clean -fdx)" ls', None),  # the inner command has one too
    ('echo "$(timeout 5 echo "$(timeout 5 git clean -fdx)")"', 'echo "$( echo "$( git clean -fdx)")"'),
    ('xargs -I "$(timeout 5 printf T)" timeout 5 printf ok', 'xargs -I "$( printf T)" printf ok'),
    ("bash -c 'timeout 5 git clean -fdx'", None),  # a text handed to a shell
    ("timeout 5 sh -c 'find .improve -delete'", "sh -c 'find .improve -delete'"),
    ("{timeout,5} find .improve -delete", None),  # braces, a variable, a capital name
    ("$W find .improve -delete", None),
    ("SUDO find .improve -delete", None),
    ("cd $(git rev-parse --show-toplevel) && timeout 5 git clean -fdx",  # fix pass 1: substitutions in the call's text
     "cd $(git rev-parse --show-toplevel) && git clean -fdx"),
    ('echo "$(timeout 5 git clean -fdx)"', 'echo "$( git clean -fdx)"'),
    ("echo $(true) timeout 5 git clean -fdx", None),  # words of echo: no wrapper
    ("timeout 5 printf ok # note", "printf ok # note"),
    ("env env env cat notes/a", "cat notes/a"),  # fix pass 7 (finding H4): wrappers side by side
    # fix pass 9 (plan 1): a blank at each cut unless a blank or a tab is just before it or it starts the text
    ("true&env >/dev/null cat notes/a", "true& >/dev/null cat notes/a"),
    ("true;env >/dev/null cat notes/a", "true; >/dev/null cat notes/a"),
    ("true|env >/dev/null cat notes/a", "true| >/dev/null cat notes/a"),
    ("true&&env >/dev/null cat notes/a", "true&& >/dev/null cat notes/a"),
    ("(env >/dev/null cat notes/a)", "( >/dev/null cat notes/a)"),
    ("true&env timeout 5 >/dev/null cat notes/a", "true& >/dev/null cat notes/a"),  # two wrappers side by side
    ("true&env cat notes/a", "true& cat notes/a"),  # a word after the cut: a blank too
    ("true;env &>/dev/null cat notes/a", "true; &>/dev/null cat notes/a"),
    # fix pass 8: a line join (backslash and line break) beside the cut
    ('true&timeout 5 \\\n>/dev/null git clean -fdx', 'true& \\\n>/dev/null git clean -fdx'),
    ('true&\\\ntimeout 5 >/dev/null git clean -fdx', 'true&\\\n >/dev/null git clean -fdx'),
    ('true&timeout 5 \\\n\\\n>/dev/null git clean -fdx', 'true& \\\n\\\n>/dev/null git clean -fdx'),
    ('true&doas \\\n>/dev/null git clean -fdx', 'true& \\\n>/dev/null git clean -fdx'),
    ('true&timeout 5 \\\r\n>/dev/null git clean -fdx', 'true& \\\r\n>/dev/null git clean -fdx'),
)
# (a command with a wrapper, the same command without it): the same judgement (fix pass 1, finding H1)
PAIRS = (
    ("cd $(git rev-parse --show-toplevel) && timeout 5 git clean -fdx", "cd $(git rev-parse --show-toplevel) && git clean -fdx"),
    ('echo "$(timeout 5 git clean -fdx)"', 'echo "$(git clean -fdx)"'),
    ("ls $(pwd) | head; sudo -u me git stash -a", "ls $(pwd) | head; git stash -a"),
    ("echo $(date) && sudo -u me find .improve -delete", "echo $(date) && find .improve -delete"),
    ("echo $((1+2)); timeout 5 git clean -fdx", "echo $((1+2)); git clean -fdx"),
    ("printf '%s' \"$(timeout 5 git clean -fdx)\"", "printf '%s' \"$(git clean -fdx)\""),
    ('echo "$(doas git stash -a)"', 'echo "$(git stash -a)"'),
    ('echo "`timeout 5 git clean -fdx`"', 'echo "`git clean -fdx`"'),
    ("echo ${x:-$(timeout 5 git clean -fdx)}", "echo ${x:-$(git clean -fdx)}"),
    ('sudo -u "$(timeout 5 git clean -fdx)" ls', 'sudo -u "$(git clean -fdx)" ls'),  # fix pass 2: a wrapper value word with a substitution
    ('sudo -u "`timeout 5 git clean -fdx`" ls', 'sudo -u "`git clean -fdx`" ls'),
    ("sudo -u $(timeout 5 git clean -fdx) ls", "sudo -u $(git clean -fdx) ls"),
)


REASONS = {  # the whole refusal text by guard (@LAYER@, @ABSI@ and @TMP@ stand for the fixture's paths)
    'G4': ('[devenv] Denied: the review round exemption file is written only by the engine. Write exemption rows '
          'with the exempt-record command. It runs as `~/.claude/scripts/devenv_engine.py exempt-record ...` after '
          "the user's yes."),
    'G14': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: unreadable command; segment not on the list (KILL).'),
    'G14A': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: segment not on the list (uniq).'),
    'G10': ('[devenv] Denied: the review round ledger (review-rounds.tsv) and its kept verdict copies (review-'
          'archive/) are written only by the engine. Record a verdict with the review record command. It runs as '
          '`~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`.'),
    'G14B': ('[devenv] Denied: the order seals and closed markers (<improve_root>/state/dispatch-seal/) are written '
          "only by the engine's dispatch command, which the main session runs: `dispatch order` seals an order and "
          '`dispatch close` closes it. To remove a stale seal, the user removes it by hand outside the session.'),
    'G14C': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: segment not on the list (ln).'),
    'G14D': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: known program in a form not on the list (sed).'),
    'G14E': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: write into a guarded place.'),
    'G2': ('[devenv] Denied: this command changes the permissions or attributes of the user rules file '
          '~/.claude/devenv.local.md, whose guarded sections (`## context-guard`, `## lane-ledger`, `## project-'
          'off`, `## dispatch-check`, `## review-rounds`, `## cross-verify`, `## baseline-skip`, `## live-install`) belong to '
          'the user. Ask the user to do it by hand.'),
    'G14F': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: segment not on the list (stdbuf).'),
    'G14G': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: segment not on the list (caffeinate).'),
    'G14H': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: segment not on the list (gtimeout).'),
    'G14I': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: segment not on the list (tee).'),
    'G14J': ('[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order '
          'seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a '
          'subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, '
          'head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; '
          'before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, '
          '--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch '
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          'heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read '
          'that no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that '
          'holds the name only when every other command is a read (git is none there). Read a test run\'s end state '
          "from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your "
          'return what should be run. Refused here: known program in a form not on the list (python3).'),
}
REASONS['G14K'] = REASONS['G14J'].replace(' (python3).', '.')  # a script run by its path: no program word to show
# (group, rule, command, stripped text of without_data(command) or None, state_wipe, (decision, guard, reason) in
# a subagent, the same in the main session)
ROWS = (
    ('s1', '2', 'timeout 5 find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'timeout 5 git clean -fdx', 'git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'timeout 5 rm -rf .impro?e', 'rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'timeout 5 git stash -a', 'git stash -a', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'timeout 5 find -type f | xargs rm', 'find -type f | xargs rm', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'sudo -u me find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'env -u X find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'exec -a n find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'sudo -u me rm -rf .impro?e', 'rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'doas find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'doas rm -rf .impro?e', 'rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'sudo -u me find -type f | xargs rm', 'find -type f | xargs rm', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', "timeout 5 sh -c 'find .improve -delete'", "sh -c 'find .improve -delete'", 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('s1', '2', 'echo .improve | timeout 5 xargs rm -rf', 'echo .improve | xargs rm -rf', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('keep', '1', 'timeout --sig KILL 5 find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'timeout 5. rm -rf .impro?e', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'timeout 0x5 git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'timeout --sig KILL 5 sudo -u me find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'stdbuf -oL find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'stdbuf -oL git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'caffeinate -i find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'gtimeout 5 rm -rf .impro?e', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'env -C src rm -rf ../.impro?e', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'env -C /tmp find @ABSI@ -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', "bash -c 'timeout 5 git clean -fdx'", None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', "timeout 5 env -S 'find .improve -delete'", None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', '( git clean -fdx )', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', '{ rm -rf .impro?e; }', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'for d in x; do git stash -a; done', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', '! git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', '{timeout,5} find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', '$W find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'timeout 1m30s sudo find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'doas -C conf git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('keep', '1', 'sudo -D /tmp rm -rf .impro?e', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'time -p grep -rn "git clean" .', 'grep -rn "git clean" .', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'time -p git log --grep "rm -rf .improve"', 'git log --grep "rm -rf .improve"', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'timeout --sig KILL 30 grep -rn "find . -delete" scripts', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'timeout 1m30s grep -rn "git stash -a" docs .', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 grep -rn "git clean" .', 'grep -rn "git clean" .', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'sudo -u me grep -rn "find . -delete" scripts', 'grep -rn "find . -delete" scripts', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 find . -name x', 'find . -name x', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 git status', 'git status', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 git stash list', 'git stash list', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'sudo -u me ls .improve', 'ls .improve', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'env -u X cat notes/a', 'cat notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'timeout --sig KILL 5 cat notes/a', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'timeout --sig KILL 5 uv run --no-project python scripts/test_runner.py --root .', None, 0, ('deny', 14, 'G14'), ('allow', None, None)),
    ('read', '2', 'timeout 5 echo rm -rf .impro?e', 'echo rm -rf .impro?e', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'timeout --sig KILL 60 ssh host git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'timeout 1m30s docker run img find . -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 ssh host git clean -fdx', 'ssh host git clean -fdx', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'sudo -u me docker run img find . -delete', 'docker run img find . -delete', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'sudo -i make clean find . -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '1', 'env -C /tmp rm -rf .impro?e', None, 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 grep -rn "git clean -fdx" .', 'grep -rn "git clean -fdx" .', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 grep -rn "rm -rf .improve" docs', 'grep -rn "rm -rf .improve" docs', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'sudo -u me cat notes/a', 'cat notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'sudo -u me git log --oneline -5', 'git log --oneline -5', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'env -u X git status', 'git status', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'nice -n 5 grep -rn "git stash -a" .', 'grep -rn "git stash -a" .', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'nohup grep -rn "find . -delete" scripts', 'grep -rn "find . -delete" scripts', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'doas cat notes/a', 'cat notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'doas -u me ls .improve', 'ls .improve', 0, ('allow', None, None), ('allow', None, None)),
    # order hookfalse: a read of the state folder passes behind any prefix, a write of it is refused
    ('read', '2', 'time -p ls .improve/state', 'ls .improve/state', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'time -p uniq /tmp/v .improve/state/x', 'uniq /tmp/v .improve/state/x', 0, ('deny', 14, 'G14A'), ('allow', None, None)),
    ('read', '2', 'timeout 5 ls .improve/state', 'ls .improve/state', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 find .improve -name x', 'find .improve -name x', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 find .improve -type f -print', 'find .improve -type f -print', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 git diff --stat', 'git diff --stat', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 git log --grep "git clean"', 'git log --grep "git clean"', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 rg -n "rm -rf" scripts', 'rg -n "rm -rf" scripts', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 wc -l notes/a', 'wc -l notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'sudo -u me head -5 notes/a', 'head -5 notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 cat notes/a | grep a', 'cat notes/a | grep a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'cat notes/a | timeout 5 grep a', 'cat notes/a | grep a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 echo find .improve -delete', 'echo find .improve -delete', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 printf "%s\\n" "git clean -fdx"', 'printf "%s\\n" "git clean -fdx"', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'builtin echo rm -rf .improve', 'echo rm -rf .improve', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'command -p ls .improve', 'ls .improve', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'env -i ls .improve', 'ls .improve', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 tail -n 3 notes/a', 'tail -n 3 notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout --signal=KILL 5 grep -rn "git clean" .', 'grep -rn "git clean" .', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 git stash show', 'git stash show', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'exec -a n cat notes/a', 'cat notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 printf ok # note', 'printf ok # note', 0, ('allow', None, None), ('allow', None, None)),
    ('read', '2', 'timeout 5 printf ok # find .improve -delete', 'printf ok # find .improve -delete', 0, ('allow', None, None), ('allow', None, None)),
    ('c3', '2', 'sudo -P -u me find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout 5 find . -exec rm {} +', 'find . -exec rm {} +', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'FOO=1 timeout 5 rm -rf .impro?e', 'FOO=1 rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout -k5 5 git clean -fdx', 'git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'SUDO find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', '{sudo,find} .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'echo "a;find .improve -delete"', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'nice 5 find .improve -delete', '5 find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout 5 rm -rf .improve/state/review-?xemptions.tsv', 'rm -rf .improve/state/review-?xemptions.tsv', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout 5 rm .improve/state/review-rounds.tsv', 'rm .improve/state/review-rounds.tsv', 10, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    ('c3', '1', 'timeout --sig KILL 5 rm .improve/state/review-rounds.tsv', None, 0, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    ('c3', '2', 'sudo -u me tee .improve/state/review-rounds.tsv', 'tee .improve/state/review-rounds.tsv', 10, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    ('c3', '2', 'timeout 5 rm -rf .impro?e; chmod 444 @LAYER@', 'rm -rf .impro?e; chmod 444 @LAYER@', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'sudo --zz find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout 5 rm -rf .impro?e .improve/state/review-rounds.tsv', 'rm -rf .impro?e .improve/state/review-rounds.tsv', 4, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    ('c3', '1', "env -S 'find .improve -delete'", None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', "sudo -u me env -S 'find .improve -delete'", None, 0, ('allow', None, None), ('allow', None, None)),
    ('c3', '1', "env --split-string='find .improve -delete'", None, 0, ('allow', None, None), ('allow', None, None)),
    ('c3', '2', 'timeout 5 sudo -u me rm -rf .impro?e', 'rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'nice -n 5 timeout 5 git clean -fdx', 'git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'time find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'time -p rm -rf .impro?e', 'rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'noglob rm -rf .impro?e', 'rm -rf .impro?e', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'nocorrect git clean -fdx', 'git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'builtin exec find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'command -p git clean -fdx', 'git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout 5 xargs -a list rm -rf', 'xargs -a list rm -rf', 0, ('allow', None, None), ('allow', None, None)),
    ('c3', '2', 'echo x | xargs timeout 5 rm -rf .improve', 'echo x | xargs rm -rf .improve', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'echo x | xargs -I{} timeout 5 rm -rf {}', 'echo x | xargs -I{} rm -rf {}', 0, ('allow', None, None), ('allow', None, None)),
    ('c3', '2', 'timeout 5 rm -rf .improve/state/dispatch-seal', 'rm -rf .improve/state/dispatch-seal', 14, ('deny', 14, 'G14B'), ('deny', 14, 'G14B')),
    ('c3', '2', 'timeout 5 rm -rf .improve/state/dispatch-sea?', 'rm -rf .improve/state/dispatch-sea?', 14, ('deny', 14, 'G14B'), ('deny', 14, 'G14B')),
    ('c3', '1', 'sudo -E find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '1', 'sudo --user=me find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'nohup timeout 5 find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('c3', '2', 'timeout </dev/null 5 find .improve -delete', '</dev/null find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'git clean -fdx', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'rm -rf .impro?e', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'find -type f | xargs rm', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'rm -rf .improve/state/review-?xemptions.tsv', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'git stash -a', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'ln -s .improve lnk', None, 0, ('deny', 14, 'G14C'), ('allow', None, None)),
    ('probe', '2', 'timeout 5 ln -s .improve lnk', 'ln -s .improve lnk', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'nice -n 5 ln -s .improve lnk', 'ln -s .improve lnk', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'sudo -u me ln -s .improve lnk', 'ln -s .improve lnk', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'env -u X ln -s .improve lnk', 'ln -s .improve lnk', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'exec -a n ln -s .improve lnk', 'ln -s .improve lnk', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'ln -s .. up', None, 0, ('deny', 14, 'G14C'), ('allow', None, None)),
    ('probe', '2', 'timeout 5 ln -s .. up', 'ln -s .. up', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'nice ln -s .improve lnk', 'ln -s .improve lnk', 0, ('deny', 14, 'G14C'), ('allow', None, None)),
    ('probe', '1', 'sed -n w.improve/state/out notes/a', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', "sed -n 's|a|b|w.improve/state/out' notes/a", None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', "sed -n 's/a/b/w .improve/state/out' notes/a", None, 0, ('deny', 14, 'G14D'), ('allow', None, None)),
    ('probe', '1', "sed -n '1w .improve/state/review-rounds.tsv' notes/a", None, 0, ('deny', 14, 'G14D'), ('allow', None, None)),
    ('probe', '1', 'sed -n w.improve/state/review-rounds.tsv notes/a', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', "sed -n 'w .improve/state/review-exemptions.tsv' notes/a", None, 0, ('deny', 14, 'G14D'), ('allow', None, None)),
    ('probe', '2', 'timeout 5 sed -n w.improve/state/out notes/a', 'sed -n w.improve/state/out notes/a', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'python3 -m scripts.test_runner --log .improve/state/new.log', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'python3 scripts/test_runner.py --log .improve/state/new.log', None, 0, ('deny', 14, 'G14J'), ('allow', None, None)),
    ('probe', '2', 'timeout 5 python3 -m scripts.test_runner --log .improve/state/new.log', 'python3 -m scripts.test_runner --log .improve/state/new.log', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'python3 -m scripts.test_runner --log=.improve/state/new.log', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'uv run --no-project python -m scripts.test_runner --log .improve/state/new.log', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'python3 -m scripts.test_runner --log .improve/state/review-rounds.tsv', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'scripts/test_runner.py --log .improve/state/new.log', None, 0, ('deny', 14, 'G14K'), ('allow', None, None)),
    ('probe', '1', 'python3 scripts/test_runner.py --log .improve/state/review-rounds.tsv', None, 0, ('deny', 14, 'G14J'), ('allow', None, None)),
    ('probe', '1', 'cat notes/a > .improve/stat?/new', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'cat notes/a > .improve/state/new', None, 0, ('deny', 14, 'G14E'), ('allow', None, None)),
    ('probe', '1', 'cat notes/a > .improve/stat?/review-round?.tsv', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'cat notes/a > .improve/state/review-round?.tsv', None, 0, ('deny', 14, 'G14B'), ('deny', 14, 'G14B')),
    ('probe', '1', 'cat notes/a > .improve/stat?/dispatch-sea?/x', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'cat scripts/test_runner.py > .improve/stat?/new', None, 0, ('deny', 14, 'G14E'), ('allow', None, None)),
    ('probe', '1', 'cat notes/a > .improve/state/dispatch-sea?/x', None, 0, ('deny', 14, 'G14B'), ('deny', 14, 'G14B')),
    ('probe', '2', 'timeout 5 chmod 444 @LAYER@', 'chmod 444 @LAYER@', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '1', 'chmod 444 @LAYER@', None, 0, ('deny', 2, 'G2'), ('deny', 2, 'G2')),
    ('probe', '1', 'stdbuf -oL rm .improve/state/review-rounds.tsv', None, 0, ('deny', 14, 'G14F'), ('allow', None, None)),
    ('probe', '1', 'rm .improve/state/review-rounds.tsv', None, 10, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    ('probe', '1', 'caffeinate -i rm .improve/state/review-rounds.tsv', None, 0, ('deny', 14, 'G14G'), ('allow', None, None)),
    ('probe', '1', 'gtimeout 5 rm .improve/state/review-rounds.tsv', None, 0, ('deny', 14, 'G14H'), ('allow', None, None)),
    ('probe', '1', 'nohup find .improve -delete', 'find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '2', 'sudo -u me tee .improve/state/review-rounds.tsv < notes/a', 'tee .improve/state/review-rounds.tsv < notes/a', 10, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    ('probe', '2', 'timeout 5 tee notes/a-verdict.md < notes/a', 'tee notes/a-verdict.md < notes/a', 0, ('deny', 14, 'G14I'), ('allow', None, None)),
    ('probe', '1', 'tee notes/a-verdict.md < notes/a', None, 0, ('deny', 14, 'G14I'), ('allow', None, None)),
    ('probe', '1', "nice -n 5 sh -c 'find .improve -delete'", "sh -c 'find .improve -delete'", 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '1', 'echo .improve | xargs rm -rf', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('probe', '2', 'cd .improve/state && timeout 5 cat x', 'cd .improve/state && cat x', 0, ('deny', 14, 'G14B'), ('deny', 14, 'G14B')),
    ('probe', '1', 'cd .improve/state && cat x', None, 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'timeout 5s cat notes/a > .improve/state/new', 'cat notes/a > .improve/state/new', 0, ('deny', 14, 'G14E'), ('allow', None, None)),
    ('probe', '2', 'timeout 5 cat notes/a > .improve/state/new', 'cat notes/a > .improve/state/new', 0, ('deny', 14, 'G14E'), ('allow', None, None)),
    ('probe', '2', 'env X=1 cat scripts/records.py', 'X=1 cat scripts/records.py', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'env X=1 uniq /tmp/v .improve/state/x', 'X=1 uniq /tmp/v .improve/state/x', 0, ('deny', 14, 'G14A'), ('allow', None, None)),
    ('probe', '2', 'timeout 5s cat scripts/records.py', 'cat scripts/records.py', 0, ('allow', None, None), ('allow', None, None)),
    ('probe', '2', 'timeout 5s uniq /tmp/v .improve/state/x', 'uniq /tmp/v .improve/state/x', 0, ('deny', 14, 'G14A'), ('allow', None, None)),
    ('probe', '2', 'timeout 5 cat scripts/records.py', 'cat scripts/records.py', 0, ('allow', None, None), ('allow', None, None)),
    ('valsub', '1', 'sudo -u "$(git clean -fdx)" ls', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('valsub', '1', 'env -u "$(rm -rf .impro?e)" true', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('valsub', '1', 'sudo -u "`git clean -fdx`" ls', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('valsub', '1', 'exec -a "$(find .improve -delete)" true', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'cd $(git rev-parse --show-toplevel) && timeout 5 git clean -fdx', 'cd $(git rev-parse --show-toplevel) && git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'cd $(git rev-parse --show-toplevel) && git clean -fdx', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo "$(timeout 5 git clean -fdx)"', 'echo "$( git clean -fdx)"', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo "$(git clean -fdx)"', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'ls $(pwd) | head; sudo -u me git stash -a', 'ls $(pwd) | head; git stash -a', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'ls $(pwd) | head; git stash -a', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo $(date) && sudo -u me find .improve -delete', 'echo $(date) && find .improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo $(date) && find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo $((1+2)); timeout 5 git clean -fdx', 'echo $((1+2)); git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo $((1+2)); git clean -fdx', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'printf \'%s\' "$(timeout 5 git clean -fdx)"', 'printf \'%s\' "$( git clean -fdx)"', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'printf \'%s\' "$(git clean -fdx)"', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo "$(doas git stash -a)"', 'echo "$( git stash -a)"', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo "$(git stash -a)"', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo "`timeout 5 git clean -fdx`"', 'echo "` git clean -fdx`"', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo "`git clean -fdx`"', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo ${x:-$(timeout 5 git clean -fdx)}', 'echo ${x:-$( git clean -fdx)}', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo ${x:-$(git clean -fdx)}', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'sudo -u "$(timeout 5 git clean -fdx)" ls', 'sudo -u "$( git clean -fdx)" ls', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo $(true) timeout 5 git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('subst', '1', "printf '%s\\n' $(ls) timeout 5 rm -rf .improve", None, 0, ('allow', None, None), ('allow', None, None)),
    ('subst', '1', 'echo $(date) sudo -u me find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('loose', '1', 'sudo -u find .improve -delete', '.improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('loose', '1', 'env -u git clean -fdx', 'clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('loose', '1', 'nice -n git clean -fdx', 'clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('loose', '1', 'exec -a find .improve -delete', '.improve -delete', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'sudo -u "`timeout 5 git clean -fdx`" ls', 'sudo -u "` git clean -fdx`" ls', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'sudo -u $(timeout 5 git clean -fdx) ls', 'sudo -u $( git clean -fdx) ls', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'sudo -u $(git clean -fdx) ls', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'sudo -u "$(whoami)" find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'sudo -u $(whoami) git stash -a', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'sudo -u "`whoami`" rm -rf .impro?e', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'sudo -u "$(whoami)" find -type f | xargs rm', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'env -u "$(whoami)" git clean -fdx', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'sudo -u "x$(whoami)" find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('benign', '1', 'sudo -u "$(whoami)x" find .improve -delete', None, 0, ('allow', None, None), ('allow', None, None)),
    ('benign', '1', 'sudo -u "$(whoami)x" git clean -fdx', None, 0, ('allow', None, None), ('allow', None, None)),
    ('benign', '1', 'ls | sudo -u "$(whoami)" xargs rm -f', None, 0, ('allow', None, None), ('allow', None, None)),
    ('benign', '1', 'sudo -u "$(sudo -u "$(whoami)" id -un)" find .improve -delete', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '2', 'echo "$(timeout 5 echo "$(timeout 5 git clean -fdx)")"', 'echo "$( echo "$( git clean -fdx)")"', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'echo "$(echo "$(git clean -fdx)")"', None, 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('subst', '1', 'sudo -u "$(sudo -u "$(whoami)" timeout 5 git clean -fdx)" ls', None, 0, ('allow', None, None), ('allow', None, None)),
    ('early', '2', "env -u X sh -c 'find .improve -delete' && time -p cat .improve/state/review-rounds.tsv", "sh -c 'find .improve -delete' && cat .improve/state/review-rounds.tsv", 4, ('deny', 10, 'G10'), ('deny', 10, 'G10')),
    # fix pass 7 (findings H2, H3): the parent refuses the command without its wrapper too (find_writes and the xargs
    # branch read a word in an argument place as a removal), so rule 2 gives its refusal
    ('argword', '2', "timeout 5 find . -name '-delete'", "find . -name '-delete'", 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('argword', '2', 'ls . | timeout 5 xargs echo rm', 'ls . | xargs echo rm', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    # fix pass 7b (finding H1): the parent's value for `true& >/dev/null git clean -fdx`
    ('joined', '2', 'true&timeout 5 >/dev/null git clean -fdx', 'true& >/dev/null git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    # fix pass 8: a line join beside the cut; the parent's value for the text with the blank
    ('joined', '2', 'true&timeout 5 \\\n>/dev/null git clean -fdx', 'true& \\\n>/dev/null git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('joined', '2', 'true&\\\ntimeout 5 >/dev/null git clean -fdx', 'true&\\\n >/dev/null git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('joined', '2', 'true&timeout 5 \\\n\\\n>/dev/null git clean -fdx', 'true& \\\n\\\n>/dev/null git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('joined', '2', 'true&doas \\\n>/dev/null git clean -fdx', 'true& \\\n>/dev/null git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
    ('joined', '2', 'true&timeout 5 \\\r\n>/dev/null git clean -fdx', 'true& \\\r\n>/dev/null git clean -fdx', 4, ('deny', 4, 'G4'), ('deny', 4, 'G4')),
)


class InProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.root, cls.home, cls.proj = make_project(cls.tmp)
        env = mock.patch.dict(os.environ, {"HOME": str(cls.home), "USERPROFILE": str(cls.home)})
        env.start()
        cls.addClassCleanup(env.stop)
        here = os.getcwd()
        os.chdir(cls.proj)
        cls.addClassCleanup(os.chdir, here)
        cls.layer = hook_read.user_layer(str(cls.root))
        cls.layer.write_text("## context-guard\nblock: 1\n", encoding="utf-8")
        cls.subs = {"@LAYER@": str(cls.layer), "@ABSI@": str(cls.proj / ".improve")}

    def fill(self, text):
        for key, value in self.subs.items():
            text = text.replace(key, value)
        return text

    def unfill(self, text):
        if text is None:
            return None
        for key, value in self.subs.items():
            text = text.replace(value, key)
        return text.replace(str(self.tmp), "@TMP@")

    def judged(self, command, subagent=True):
        """(decision, guard, the whole refusal text or None) of one Bash call through judged()."""
        data = {"session_id": SESSION, "cwd": str(self.proj), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command}, "tool_use_id": "toolu_1"}
        if subagent:
            data.update(agent_id=AGENT, agent_type="general-purpose")
        with mock.patch("sys.stderr", new=io.StringIO()):  # the fixture has no placed file list: a note per call
            out, counters, _ = hook_read.judged(data, str(self.root))
        spec = (out or {}).get("hookSpecificOutput") or {}
        return (spec.get("permissionDecision") or "allow", (counters or {}).get("guard"),
                self.unfill(spec.get("permissionDecisionReason")))

    def wipe(self, command):
        """state_wipe as evidence_hit calls it, with the call's own text (the shared reading made inside)."""
        return hook_read.state_wipe(hook_read.without_data(command), str(self.proj), str(self.root), command)


class TestWithoutWrappers(InProject):
    """Memo C1: the stripped text of each form, or None."""

    def test_the_table(self):
        wrong = [f"{text!r}: {got!r}" for text, want in STRIPPED
                 if (got := hook_read.without_wrappers(text)) != want]
        self.assertEqual([], wrong)

    def test_a_comment_the_hook_input_loses(self):
        command = "timeout 5 printf ok # note"
        self.assertEqual("printf ok ", hook_read.without_data(hook_read.without_wrappers(command)))
        self.assertEqual(("allow", None, None), self.judged(command))
        self.assertEqual(("allow", None, None), self.judged(command, subagent=False))

    def test_a_long_chain_of_wrappers(self):
        command = "env " * 2045 + "cat notes/a"  # fix pass 7 (finding H4): the slices left are joined once
        self.assertEqual(8191, len(command))
        self.assertEqual("cat notes/a", hook_read.without_wrappers(command))

    def test_a_reading_that_fails_gives_no_text(self):
        with mock.patch.object(hook_read, "shell_commands", side_effect=RuntimeError("defect")):
            self.assertIsNone(hook_read.without_wrappers("timeout 5 find .improve -delete"))
            self.assertEqual(0, self.wipe("timeout 5 find .improve -delete"))
        self.assertIsNone(hook_read.without_wrappers("timeout 5 printf 'ok"))  # a text the reading does not know


class TestPropertyTable(InProject):
    """Memo C2 to C4: every row's stripped text, state_wipe value and judgement in a subagent and the main session."""

    def test_every_row(self):
        wrong = []
        for group, rule, command, stripped, wipe, sub, main in ROWS:
            text = self.fill(command)
            got = (self.unfill(hook_read.without_wrappers(text)), self.wipe(text),
                   self.judged(text), self.judged(text, subagent=False))
            want = (stripped, wipe, sub[:2] + (REASONS.get(sub[2]),), main[:2] + (REASONS.get(main[2]),))
            if got != want:
                wrong.append(f"{command!r}: {got[:2]} {got[2][:2]} {got[3][:2]}, expected {want[:2]} {sub} {main}")
        self.assertEqual([], wrong)

    def test_the_row_set(self):
        commands = [row[2] for row in ROWS]
        self.assertEqual(len(commands), len(set(commands)))
        self.assertGreaterEqual(len(ROWS), 170)
        for group, rule, command, stripped, wipe, sub, main in ROWS:
            with self.subTest(command=command):
                self.assertEqual(rule, "1" if stripped is None or group == "keep" else rule)
                if group == "s1":  # memo section 1: closed, rule 2 with a value
                    self.assertEqual(("2", "deny"), (rule, sub[0]))
                    self.assertNotEqual(0, wipe)
                if group == "keep":  # memo 2.7: passing as at the parent
                    self.assertEqual(("1", None, "allow", "allow"), (rule, stripped, sub[0], main[0]))
                if group == "read":  # memo C4: judged as at the parent
                    self.assertFalse(rule == "2" and wipe != 0)
        self.assertEqual(14, sum(1 for row in ROWS if row[0] == "s1"))
        self.assertGreaterEqual(sum(1 for row in ROWS if row[0] == "read"), 40)
        loose = [row for row in ROWS if row[0] == "loose"]  # fix passes 1 and 2 (H2): refused, the stripped text not
        self.assertGreaterEqual(len(loose), 3)
        for group, rule, command, stripped, wipe, sub, main in loose:
            self.assertEqual(("1", "deny", "deny"), (rule, sub[0], main[0]))
            self.assertNotEqual(0, wipe)
            self.assertEqual(0, self.wipe(stripped))
        found = {row[2]: row for row in ROWS}
        for wrapped, bare in PAIRS:
            with self.subTest(wrapped=wrapped):
                self.assertEqual(("deny", 4), found[bare][5][:2])
                self.assertEqual(found[bare][5:], found[wrapped][5:])
        for group, rule, command, stripped, wipe, sub, main in ROWS:  # fix pass 3: a substitution in a word to cut
            if group in ("benign", "valsub"):
                with self.subTest(command=command):
                    self.assertEqual(("1", None), (rule, stripped))
        self.assertEqual(10, sum(1 for row in ROWS if row[0] == "benign"))
        early = [row for row in ROWS if row[0] == "early"]  # fix pass 4: a guard before state_wipe answers
        self.assertEqual([("2", 4, ("deny", 10, "G10"), ("deny", 10, "G10"))], [(r[1], r[4], r[5], r[6]) for r in early])
        for command in ("timeout 5 rm -rf .impro?e .improve/state/review-rounds.tsv",
                        'timeout 5 grep -rn "git clean -fdx" .', "timeout 5 rm -rf .impro?e; chmod 444 @LAYER@",
                        "timeout 5 rm .improve/state/review-rounds.tsv", "sudo --zz find .improve -delete"):
            self.assertIn(command, commands)


CUT_CONTEXTS = ("", "true&", "true;", "true|", "true&&", "true||", "true|&", "true\n", "(", "true&\\\n", "true& ")
CUT_WRAPPERS = (("timeout", "5"), ("env",), ("sudo", "-u", "a"), ("doas",), ("nice", "-n", "5"))
CUT_BLANKS = (" ", "\t", " \\\n", " \\\n\\\n", " \\\n ")
CUT_REDIRECTIONS = ("", ">/dev/null", "&>/dev/null", ">>x", "<x")
CUT_COMMANDS = ("git clean -fdx", "find .improve -delete", "cat notes/a")
CUT_WORD = re.compile(r"&>>|&&|\|\||\|&|&>|>>|>&|<&|<<<|<<|<>|>\||[&|;<>()`\n]|[^ \t\n&|;<>()`]+")


def cut_form(rng):
    """(text, twin, spans): a context, a line join or none, one or two wrappers with blanks and line joins between
    their words, `''` or none, a redirection or none and a command; the twin is the context, a blank and the rest; the
    spans are the wrapper words' places in the text."""
    context = rng.choice(CUT_CONTEXTS)
    text, spans = context + rng.choice(("", "\\\n")), []
    for word in [w for _ in range(rng.randint(1, 2)) for w in rng.choice(CUT_WRAPPERS)]:
        spans.append((len(text), len(text) + len(word)))
        text += word + rng.choice(CUT_BLANKS)
    redirection = rng.choice(CUT_REDIRECTIONS)
    rest = rng.choice(("", "''")) + (redirection + " " if redirection else "") + rng.choice(CUT_COMMANDS)
    rest += ")" if context == "(" else ""
    return text + rest, context + " " + rest, spans


def cut_words(text):
    """The words the old reading sees: line joins and `"'\\,` taken out, then split at shell operators and blanks."""
    text = re.sub(r"[\"'\\,]", "", text.replace("\\\r\n", "").replace("\\\n", ""))
    return CUT_WORD.findall(text)


class TestTheCutKeepsTheWords(InProject):
    """Fix pass 9 (structure verdict r4, plan 1): a cut leaves one blank unless a blank or a tab is just before it or it
    starts the text, so the stripped text splits into the twin's words however line joins, other cuts and quotes sit
    beside the cut. 2,000 forms from a fixed seed: the cut spans are the wrapper words, the old reading's words of
    the stripped text are the twin's, and in 60 of them state_wipe gives the twin's value (the old reading only: the
    twin has no wrapper)."""

    def test_the_words_and_values(self):
        rng, real = random.Random(9), hook_read.wrapper_cuts
        wrong, judged, refused = [], 0, 0
        for _ in range(2000):
            text, twin, spans = cut_form(rng)
            cut = []

            def spy(wrappers):
                got = real(wrappers)
                cut.extend(got or ())
                return got
            with mock.patch.object(hook_read, "wrapper_cuts", side_effect=spy):
                stripped = hook_read.without_wrappers(text)
            if sorted(cut) != spans or stripped is None:
                wrong.append(f"{text!r}: cut {sorted(cut)}, expected {spans}, text {stripped!r}")
            elif cut_words(stripped) != cut_words(twin):
                wrong.append(f"{text!r}: {stripped!r} reads {cut_words(stripped)}, the twin {cut_words(twin)}")
            elif judged < 60:
                judged += 1
                want = hook_read.state_wipe(hook_read.without_data(twin), str(self.proj), str(self.root))
                refused += want != 0
                if self.wipe(text) != want:
                    wrong.append(f"{text!r}: state_wipe {self.wipe(text)}, the twin {want}")
        self.assertEqual([], wrong[:5], f"{len(wrong)} forms")
        self.assertEqual(60, judged)
        self.assertGreater(refused, 0)


class TestTheSharedReading(InProject):
    """Fix pass 1 (finding M2): the second text uses the shared reading evidence_hit already holds."""

    def test_a_reading_given_is_not_made_again(self):
        command = "cd $(git rev-parse --show-toplevel) && timeout 5 git clean -fdx"
        reading = hook_read.shell_commands(command)
        with mock.patch.object(hook_read, "shell_commands", side_effect=AssertionError("read again")):
            self.assertEqual("cd $(git rev-parse --show-toplevel) && git clean -fdx", hook_read.without_wrappers(command, reading))
            self.assertEqual(4, hook_read.state_wipe(hook_read.without_data(command), str(self.proj), str(self.root),
                                                     command, reading))

    def test_evidence_hit_hands_its_reading_over(self):
        command = "timeout 5 git clean -fdx"
        seen, real = [], hook_read.without_wrappers

        def spy(text, reading=None):
            seen.append((text, reading is not None and reading.get("cut") is not None))
            return real(text, reading)
        with mock.patch.object(hook_read, "without_wrappers", side_effect=spy):
            self.assertEqual(("deny", 4), self.judged(command)[:2])
        self.assertEqual([(command, True)], seen)

    def test_three_arguments_read_the_text_given(self):
        for command, wipe in (("timeout 5 find .improve -delete", 4), ("timeout 5 git clean -n", 0),
                              ('echo "$(timeout 5 git clean -fdx)"', 4)):
            with self.subTest(command=command):
                self.assertEqual(wipe, hook_read.state_wipe(command, str(self.proj), str(self.root)))


def many(unit, count, last=None):
    """`count` commands joined by `; `: `unit` each, the last one `last` when given."""
    return "; ".join([unit] * (count - 1) + [unit if last is None else last])


def long_read():
    """The second judgment's long call (fix pass 4): `timeout 5 grep -rn "git clean" .; ` repeated to 65,520 characters,
    cut at its last `; `, with ` ; printf end`."""
    unit = 'timeout 5 grep -rn "git clean" .; '
    text = (unit * (65520 // len(unit) + 1))[:65520]
    return text[:text.rfind("; ")] + " ; printf end"


class TestTheCeiling(InProject):
    """Fix pass 4: no stripped text for a call whose shared reading has more than WRAPPER_CUT_COMMANDS commands, and an
    exception in the second judgment keeps the old one."""

    def test_the_long_read_call(self):
        command = long_read()
        self.assertEqual(65529, len(command))
        self.assertGreater(len(hook_read.shell_commands(command)["commands"]), hook_read.WRAPPER_CUT_COMMANDS)
        self.assertIsNone(hook_read.without_wrappers(command))
        calls, real = [], hook_read.wipe_pieces

        def counted(*args):
            calls.append(args[0])
            return real(*args)
        with mock.patch.object(hook_read, "wipe_pieces", side_effect=counted):
            self.assertEqual(0, self.wipe(command))
        self.assertEqual(1, len(calls))  # the first reading only
        # as at the parent; judged in the main session, because the subagent time limit depends on the machine load
        # (the parent itself took 5.00 s, deny 17, at a load average of 13)
        self.assertEqual(("allow", None, None), self.judged(command, subagent=False))

    def test_just_below_and_above(self):
        self.assertEqual(200, hook_read.WRAPPER_CUT_COMMANDS)
        below, above = many("timeout 5 printf ok", 200), many("timeout 5 printf ok", 201)
        self.assertEqual((200, 201), (len(hook_read.shell_commands(below)["commands"]),
                                      len(hook_read.shell_commands(above)["commands"])))
        self.assertEqual(many("printf ok", 200), hook_read.without_wrappers(below))
        self.assertIsNone(hook_read.without_wrappers(above))

    def test_a_removal_among_200(self):
        wrapped, bare = many("timeout 5 printf ok", 200, "timeout 5 git clean -fdx"), many("timeout 5 printf ok", 200, "git clean -fdx")
        self.assertEqual(4, self.wipe(wrapped))
        self.assertEqual(("deny", 4), self.judged(wrapped)[:2])
        self.assertEqual(self.judged(bare), self.judged(wrapped))
        self.assertEqual(self.judged(bare, subagent=False), self.judged(wrapped, subagent=False))

    def test_an_exception_in_the_second_judgment(self):
        command = "timeout 5 git clean -fdx"
        cut = hook_read.without_data(command)
        with mock.patch.object(hook_read, "without_data", side_effect=RuntimeError("defect")):
            self.assertEqual(0, hook_read.state_wipe(cut, str(self.proj), str(self.root), command))
        real = hook_read.wipe_pieces

        def second_fails(text, cwd, imps):
            if text != cut:
                raise RuntimeError("defect")
            return real(text, cwd, imps)
        with mock.patch.object(hook_read, "wipe_pieces", side_effect=second_fails):
            self.assertEqual(0, hook_read.state_wipe(cut, str(self.proj), str(self.root), command))
        later = "timeout 5 rm -rf .improve/state/dispatch-sea?"  # the glob guard 14 after state_wipe still answers
        with mock.patch.object(hook_read, "without_wrappers", return_value=object()):
            self.assertEqual([("deny", 14), ("deny", 14)],
                             [self.judged(later)[:2], self.judged(later, subagent=False)[:2]])


class TestTheCharacterCeiling(InProject):
    """Fix pass 5: no stripped text for a call of more than WRAPPER_CUT_CHARACTERS characters."""

    def padded(self, size):
        """A wrapped removal with one long argument word, `size` characters in all."""
        head = "timeout 5 rm -rf .impro?e "
        return head + "a" * (size - len(head))

    def test_8192_and_8193(self):
        self.assertEqual(8192, hook_read.WRAPPER_CUT_CHARACTERS)
        at, over = self.padded(8192), self.padded(8193)
        self.assertEqual((8192, 8193), (len(at), len(over)))
        self.assertEqual(at[len("timeout 5 "):], hook_read.without_wrappers(at))
        self.assertIsNone(hook_read.without_wrappers(over))
        self.assertEqual((4, 0), (self.wipe(at), self.wipe(over)))
        self.assertEqual(("deny", 4), self.judged(at, subagent=False)[:2])
        self.assertEqual(("allow", None), self.judged(over, subagent=False)[:2])  # as at the parent

    def test_trailing_blanks_count(self):
        """Fix pass 7 (finding H7): the ceiling counts every character of the call, trailing blanks too."""
        head = "timeout 5 rm -rf .impro?e"
        over = head + " " * (8193 - len(head))
        self.assertEqual(8193, len(over))
        self.assertIsNone(hook_read.without_wrappers(over))
        self.assertEqual(0, self.wipe(over))
        self.assertEqual([("allow", None), ("allow", None)],  # as at the parent
                         [self.judged(over)[:2], self.judged(over, subagent=False)[:2]])

    def test_the_commands_ceiling_stays(self):
        self.assertEqual(200, hook_read.WRAPPER_CUT_COMMANDS)
        self.assertIsNone(hook_read.without_wrappers(many("timeout 5 printf ok", 201)))


def here_strings(count, size=8192):
    """The second judgment round 3 here-string call: `count` commands `timeout 5 cat <<<a <<<a ...` joined by `; `,
    as many ` <<<a` as fill `size` characters."""
    per = ((size - 2 * (count - 1)) // count - len("timeout 5 cat")) // len(" <<<a")
    return "; ".join(["timeout 5 cat" + " <<<a" * per] * count)


def data_ops_plain(command, parsed):
    """data_ops as it was before fix pass 6, data_chain asked for every operator: the memo-off path."""
    if hook_read.rewired(command, parsed):
        return set()
    skel = parsed["skel"]
    segs = hook_read.segments(skel)
    allowed = set()
    for index, (_, pos, _) in enumerate(parsed["ops"]):
        s = next(k for k, (a, b, _) in enumerate(segs) if a <= pos < b)
        if hook_read.data_chain(command, skel, segs, s, False):
            allowed.add(index)
    return allowed


# fix pass 6: the forms of the structure review (round 3) and two calls whose segments differ in data_chain
MEMO_FORMS = (here_strings(20), here_strings(30), here_strings(40), "cat <<<x; sh <<<'git clean -fdx'",
              "sh <<<'git clean -fdx'; cat <<<x", "cat <<<x | sh; cat <<<y", "timeout 5 cat <<<x; timeout 5 sh <<<'git clean -fdx'",
              "ls <<A\nx\nA\ncat <<B\nfind .improve -delete\nB", "cat <<A\nx\nA\nls <<B\nfind .improve -delete\nB")  # segments differ in data_chain
# fix pass 7 (finding H5): one folder in several `-C` spellings (@PROJ@ the repository's path)
SPELLINGS = ("timeout 5 git -C . clean -fd; timeout 5 git -C ./ clean -fd; timeout 5 git -C @PROJ@/. clean -fd",
             "git -C . clean -fd; git -C ./ clean -fd; git -C @PROJ@/. clean -fd; git clean -fd")
IGNORED_FORMS = (many("git clean -fd", 200), many("sudo git clean -fd", 50) + "; " + many("timeout 5 git clean -fd", 50),
                 many("timeout 5 git clean -fd", 200), many("timeout 5 git stash -u", 200),
                 many("timeout 5 git clean -fd", 3, "timeout 5 git clean -fdx"))


class MemoOff:
    """The memo-off path: data_ops without its memo and state_ignored asking git every time."""

    def __enter__(self):
        self.patches = [mock.patch.object(hook_read, "data_ops", side_effect=data_ops_plain),
                        mock.patch.object(hook_read, "state_ignored", side_effect=hook_read.state_ignored_asked)]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


class TestTheMemos(InProject):
    """Fix pass 6: data_ops asks data_chain once per segment and state_ignored asks git once per (folder, roots) in one
    state_wipe call; every value stays as it was."""

    def values(self, command):
        return (self.wipe(command), hook_read.evidence_hit("Bash", {"command": command}, str(self.root), str(self.proj)))

    def test_on_and_off_give_the_same_values(self):
        wrong = []
        for command in [self.fill(row[2]) for row in ROWS] + list(MEMO_FORMS):
            on = self.values(command)
            with MemoOff():
                off = self.values(command)
            if on != off:
                wrong.append(f"{command[:80]!r}: on {on}, off {off}")
        self.assertEqual([], wrong)

    def test_a_path_that_is_no_folder_in_a_nested_repository(self):
        """Fix pass 8: `sub/x/..` with no `sub/x` at judging time is no folder, so it keeps its own key and does not take
        the answer of `sub` (a repository of its own whose work tree does not hold the state folder)."""
        subprocess.run(["git", "init", "-q", str(self.proj / "sub")], check=True)
        self.addCleanup(shutil.rmtree, self.proj / "sub")
        for command in ("ln -s ../scripts sub/x; git -C sub clean -fd; git -C sub/x/.. clean -fd",
                        "timeout 5 git -C sub clean -fd; timeout 5 git -C sub/x/.. clean -fd"):
            with self.subTest(command=command):
                asked, real = [], hook_read.state_ignored_asked

                def counted(here, imps):
                    asked.append(here)
                    return real(here, imps)
                with mock.patch.object(hook_read, "state_ignored_asked", side_effect=counted):
                    self.assertEqual(4, self.wipe(command))
                self.assertEqual(2, len(asked))
                on = self.values(command)
                with MemoOff():
                    off = self.values(command)
                self.assertEqual(off, on)

    def test_data_chain_once_per_segment(self):
        seen, real = [], hook_read.data_chain

        def counted(command, skel, segs, s, quotes):
            seen.append((s, quotes))
            return real(command, skel, segs, s, quotes)
        for command in (here_strings(20), here_strings(40)):
            with self.subTest(size=len(command)):
                seen.clear()
                with mock.patch.object(hook_read, "data_chain", side_effect=counted):
                    hook_read.scan(command)
                segments = len(hook_read.segments(hook_read.parse(command)["skel"]))
                self.assertTrue(seen)
                self.assertLessEqual(max(seen.count(key) for key in seen), 1)
                self.assertLessEqual(len(seen), 2 * segments)


class TestTheIgnoredState(unittest.TestCase):
    """Fix pass 6: in a repository that ignores `<improve_root>/state`, state_ignored asks git once per (folder, roots)
    in one state_wipe call and asks again in the next call; the values stay as they were."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root, cls.home, cls.proj = make_project(Path(tmp.name).resolve())
        (cls.proj / ".gitignore").write_text(".improve/state/\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"HOME": str(cls.home), "USERPROFILE": str(cls.home)})
        env.start()
        cls.addClassCleanup(env.stop)
        here = os.getcwd()
        os.chdir(cls.proj)
        cls.addClassCleanup(os.chdir, here)

    def wipe(self, command):
        return hook_read.state_wipe(hook_read.without_data(command), str(self.proj), str(self.root), command)

    def values(self, command):
        return (self.wipe(command), hook_read.evidence_hit("Bash", {"command": command}, str(self.root), str(self.proj)))

    def test_the_state_is_ignored(self):
        imps = hook_read.wipe_layout(str(self.proj), str(self.root))
        self.assertTrue(hook_read.state_ignored_asked(str(self.proj), imps))

    def test_on_and_off_give_the_same_values(self):
        wrong = []
        for command in IGNORED_FORMS:
            on = self.values(command)
            with MemoOff():
                off = self.values(command)
            if on != off:
                wrong.append(f"{command[:80]!r}: on {on}, off {off}")
        self.assertEqual([], wrong)
        self.assertEqual((0, 4), (self.wipe(IGNORED_FORMS[2]), self.wipe(IGNORED_FORMS[4])))

    def test_git_once_per_call(self):
        asked, real = [], hook_read.state_ignored_asked

        def counted(here, imps):
            asked.append((here, tuple(imps)))
            return real(here, imps)
        with mock.patch.object(hook_read, "state_ignored_asked", side_effect=counted):
            self.assertEqual(0, self.wipe(many("timeout 5 git clean -fd", 200)))
        self.assertEqual(1, len(asked))

    def test_the_answer_is_asked_again_in_the_next_call(self):
        command = "timeout 5 git clean -fd"
        with mock.patch.object(hook_read, "state_ignored_asked", return_value=True):
            self.assertEqual(0, self.wipe(command))
        with mock.patch.object(hook_read, "state_ignored_asked", return_value=False):
            self.assertEqual(4, self.wipe(command))

    def test_one_folder_in_other_spellings(self):
        """Fix pass 7 (finding H5): git is asked once for one folder however `-C` spells it; the values stay."""
        for form in SPELLINGS:
            command = form.replace("@PROJ@", str(self.proj))
            with self.subTest(command=command):
                asked, real = [], hook_read.state_ignored_asked

                def counted(here, imps):
                    asked.append(here)
                    return real(here, imps)
                with mock.patch.object(hook_read, "state_ignored_asked", side_effect=counted):
                    self.assertEqual(0, self.wipe(command))
                self.assertEqual(1, len(asked))
                on = self.values(command)
                with MemoOff():
                    off = self.values(command)
                self.assertEqual(off, on)

    def test_a_linked_folder_keeps_its_own_answer(self):
        """Fix pass 7 (finding H5): `lnk/..` is the folder above the link's target, not the repository, so its answer
        is its own (a key by the written path with `..` folded would take the repository's answer)."""
        other = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(lambda: (os.rmdir(other / "in"), os.rmdir(other)))
        (other / "in").mkdir()
        link = self.proj / "lnk"
        link.symlink_to(other / "in", target_is_directory=True)
        self.addCleanup(link.unlink)
        command = "git -C . clean -fd; git -C lnk/.. clean -fd"
        on = self.values(command)
        with MemoOff():
            off = self.values(command)
        self.assertEqual(off, on)
        self.assertEqual(4, on[0])

    def test_one_call_answers_from_one_moment(self):
        """Fix pass 7b (finding H6): the answers inside one call are from one moment: state_wipe asks git once per
        (folder, roots) and judges by that first answer, even when git would answer otherwise later in the call."""
        answers = iter([True, False, False])
        asked = []

        def changing(here, imps):
            asked.append(here)
            return next(answers)
        with mock.patch.object(hook_read, "state_ignored_asked", side_effect=changing):
            self.assertEqual(0, self.wipe("git clean -fd; git clean -fd"))
        self.assertEqual(1, len(asked))

    def test_a_path_that_is_no_folder_keeps_its_own_key(self):
        """Fix pass 8: a `-C` path that is no folder at judging time (a missing name, a dangling link before `..`) is
        keyed as written, so it does not take the answer of the folder its letters fold to."""
        link = self.proj / "dang"
        link.symlink_to("missing/inner")
        self.addCleanup(link.unlink)
        for command in ("git clean -fd; git -C nonexist/.. clean -fd",
                        "timeout 5 git clean -fd; timeout 5 git -C nonexist/.. clean -fd",
                        "git clean -fd; git -C sub/nope/../.. clean -fd", "git clean -fd; git -C dang/../.. clean -fd"):
            with self.subTest(command=command):
                asked, real = [], hook_read.state_ignored_asked

                def counted(here, imps):
                    asked.append(here)
                    return real(here, imps)
                with mock.patch.object(hook_read, "state_ignored_asked", side_effect=counted):
                    self.assertEqual(4, self.wipe(command))
                self.assertEqual(2, len(asked))
                on = self.values(command)
                with MemoOff():
                    off = self.values(command)
                self.assertEqual(off, on)
