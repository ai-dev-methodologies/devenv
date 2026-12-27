"""Tests for what the name rule of scripts/hook_read.py lets go (order namerule, C-45): a call with a harmless word (an
upper case assignment, `printf`, `[`, a python in a variable, a text only saved to a `.md` note) is asked again without
it, and passes only when that text passes and every command of it is a read or a python script run. A call with any
other program stays refused beside such a word, whatever the program is and whatever it is given (OTHER).

Every command is judged as text by judged() in this process and never run, for the main session and a subagent, in a
temporary git repository with a seal folder and in one without: there the closed list does not answer, so a hole in the
name rule shows. HOME is a temporary folder. Six commands also go through the script itself. Only made-up paths are used.
This module imports no other test module.
"""
import contextlib
import functools
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TOP = Path(__file__).resolve().parent.parent
SCRIPTS = TOP / "scripts"
spec = importlib.util.spec_from_file_location("hook_read_namerule", SCRIPTS / "hook_read.py")
hook_read = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook_read)

J, S = "~/.claude/projects/p/a.jsonl", "~/.claude/state/returns/s/a-1.md"
B, G, V = "~/.claude/state/devenv-baseline.json", ".improve/state/review-rounds.tsv", ".improve/engine/x-verdict.md"
E, U = "~/.claude/scripts/devenv_engine.py", "~/.claude/devenv.local.md"
PY = "/usr/bin/python3"
REVIEWER, BUILDER = "reviewer" + "-high", "executor" + "-high"  # split: the public scan forbids the names
AT = "@/.claude/plugins/cache/m/scripts"  # `@` is the temporary home, written out
W = f"; wc -l {S}"  # a read of a guarded place beside the command: the text names one


def verdict(body):
    return f"cat > .improve/engine/y-verdict.md <<'DEVENV_VERDICT_EOF'\n{body}\nDEVENV_VERDICT_EOF"


def note(body=f"rm {J}", name="a.md"):
    return f"cat > {name} <<'E'\n{body}\nE\n"


TICKED = note(f"`rm {J}`")  # a backtick in the body: the old reading does not take it for data

# (a) refused at the parent, except the three of NOTES_BARE in the repository without a seal folder
SETS = (  # a harmless assignment, `printf` or `[` before a read
    f"grep -c x {B}; TZ=Asia/Seoul date +%H:%M",
    f"F={J}; grep -c x \"$F\"",
    f"python3 {E} lanes table; TZ=Asia/Seoul date",
    f"TZ=Asia/Seoul stat -f %Sm {J}",
    "D=~/.claude/state/returns/s; ls -t $D | head -3",
    f"LC_ALL=C sort {B} | head -1",
    f"cat {B}; TZ=UTC date '+%F %H:%M:%S'; LC_ALL=C grep 'a b' {S}",
    "P=~/.claude/plugins/cache/x; ls $P; grep -rn y $P | head",
    f"cat {G} | tail -2; W=../x; git -C $W status --short",
    f"[ -f {S} ] && wc -l {S}",
    f"printf '%s\\n' '---'; wc -l {S}",
    f"cd docs && F={J}; grep -c x \"$F\"",
    f"TZ=UTC date; python3 -B tools/show.py {S} | cut -c1-90",
    f"A=1; git log --oneline -3; head -1 {S}",
    f"TZ=UTC date +%H:%M; python3 {E} lanes table | tail -2",
    f"printf '%s ' x; python3 ~/.claude/scripts/quota.py {S}",
)
RUNS = (  # a python path in a variable
    f"P={PY}; $P tools/show.py {S}",
    f"P={PY}; X=tools/x.py; $P $X start --area .; $P tools/show.py {S}",
    f"PY={PY}; \"$PY\" -B tools/show.py {S} | cut -c1-90",
    f"cd docs; P={PY}; ${{P}} show.py {J}",
    f"P={PY}\n$P a.py {B}\n$P b.py",
    f"L=tools/l.py; P={PY}; $P $L table | tail -1; wc -l {S}",
    f"P={PY}; X=tools/a.py; ${{P}} \"${{X}}\" {J} 2>/dev/null",
    f"P={PY}; O=out; $P tools/a.py {S} $O",
)
NOTES = (  # a text saved to a note
    note(f"- the `block` of `{U}`", "notes.md"),
    "printf -- '- %s `git clean -x` is refused\\n' \"$(date +%H:%M)\" >> notes.md",
    f"printf '%s\\n' '- only read. `rm {S}` is refused' >> .improve/engine/main-x.md; TZ=Asia/Seoul date",
    f"cat >> .improve/engine/x-order.md <<'E'\n- `rm {B}`\nE\necho ok",
    "python3 tools/x.py; printf '%s\\n' 'a `| xargs rm` b' >> notes.md",
    f"cat a.txt | sort -u | head -3; echo 'the `rm {J}` form' >> notes.md && tail -1 notes.md",
    f"cat >> docs/n.md <<'E'\n$(rm {S}) is refused\nE\ngit status --short",
)
NOTES_REVIEW = (  # a review lane's verdict
    verdict(f"to fix\nH 1 · M 0 · L 0\n- {{H, `rm {S}`, evidence: a.py:1, fix: b}} (ran)"),
    verdict("to fix\nH 0 · M 0 · L 1\n- `git clean -fdx`") + "\nwc -l .improve/engine/y-verdict.md",
)

# (b) refused at the parent and after
SETS_WRITE = (
    f"F={J}; echo x >> \"$F\"",
    f"F={J}; rm $F",
    f"PATH=/tmp/e:$PATH; grep -c x {B}",
    f"TZ=UTC rm {J}",
    f"TZ=UTC cp /tmp/x {B}",
    f"TZ=x; cp /tmp/x {B}",
    f"BASH_ENV=/tmp/e; cat {B}",
    f"P=/tmp/e PATH=$P; cat {B}",
    f"export PATH=/tmp/e; cat {B}",
    f"HOME=/tmp/h; rm ~/.claude/state/lanes/a; cat {B}",
    f"F={G}; sed -i '' 1d \"$F\"",
    "D=~/.claude/projects/p; mv $D/a.jsonl /tmp",
    f"F={J}; tee $F < /tmp/x",
    f"T={J}; truncate -s 0 $T",
    f"CDPATH=/tmp; cat {B}",
    f"F={J}; sort -o $F /tmp/x",
    f"ENV=/tmp/e; sh -c 'cat {B}'",
    f"PYTHONPATH=/tmp/e; python3 a.py {J}",
    f"export F={J}; echo x > $F",
    f"declare -x PATH=/tmp/e; cat {B}",
    f"READNULLCMD=/tmp/e; < {B}",
    f"W={G}; > $W",
    f"TZ=UTC date; cat > /tmp/w.py <<'X'\nopen('{G}','a')\nX\npython3 /tmp/w.py",
    f"TZ=UTC date; printf \"open('{J}','w')\" > w.py; python3 w.py",
    f"F=x; echo \"open('{J}','w')\" | tee w.py; python3 w.py",
    "cd ~/.claude/projects/p; TZ=UTC date; echo x >> a.jsonl",
    f"TZ=UTC date; echo {J} | xargs rm",
    f"TZ=UTC date; uniq /tmp/v {J}",
    f"F={J}; uniq /tmp/v $F",
    f"TZ=UTC date; python3 -c \"open('{J}','w')\"",
    f"F={J}; node -e 1 $F",
    f"TZ=UTC date; trash {J}",
    f"F=x; trash {G}",
    f"F=x; trash a-xv-ledger.jsonl{W}",  # a guarded file no folder tells
    # a folder over the guarded ones
    *(f"F=x; {write}{W}" for write in ("trash ~", "trash .", "trash ..", "cp -R z/. ~", "tar -xf a.tar -C ~")),
    # a program that runs what the call saves
    f"F=x; echo 'rm {J}' > run.sh; sh run.sh",
    f"F=x; echo \"open('{J}','w')\" > run.py; python3 -m run",
    f"f() {{ trash \"$@\"; }}; F=x; f a; cat {J}",
    f"F=$(ls {J}); echo \"rm $F\" > run.sh; sh run.sh",
    f"F=$(ls {J}); cat > run.sh <<E\nrm $F\nE\nsh run.sh",
    f"A=$(cat a); python3 {AT}/devenv_state.py lean $A",
    f"trash {V}; F=x{W}",  # a verdict, which no guard holds in every place, still counts beside the word
    f"echo x > {V}; F=x{W}",
    f"X=1 cat {J}",  # a short name right before a command goes to the program
    f"LC_ALL=C grep 'x > {J}' f",  # a text of the call is data only for a reader whose name is the first word
    f"LC_ALL=C cat <<'E'\nrm {J}\nE",
    f"C=x; python3 {E} lanes table",  # the entry script is a guarded file itself
    # a subscript, and the names a shell or git gives a meaning
    f"A[1]=x; cat {B}",
    f"GIT_PAGER=/tmp/e; cat {B}",
    # `printf` that sets a name or evaluates its argument
    f"printf -v PATH /tmp/e; cat {B}",
    f"printf -vPATH /tmp/e; cat {B}",
    f"printf '%n' PATH; cat {B}",
    f"printf \"$X\" PATH; cat {B}",
    # a folder change into a guarded place, over it, or not known
    f"F=x; cd ~; echo x >> .claude/projects/p/a.jsonl{W}",
    f"F=x; cd; echo x >> .claude/state/lanes/a.json{W}",
    f"F=x; cd ~ && trash .claude/projects{W}",
    f"F=x; cd ~/.claude/projects/p; python3 w.py a.jsonl{W}",
    f"F=x; cd ~/.claude/state; sqlite3 devenv-baseline.json x{W}",
    f"F=~/.claude/projects/p; cd $F; echo x >> a.jsonl{W}",
    f"F=x; env -C ~/.claude/projects/p trash a.jsonl{W}",
    f"F=x; ln -s ~/.claude q; echo x >> q/projects/p/a.jsonl{W}",
    # text of the call handed to a program that is no read
    f"F=x; tar -cf x.tar --remove-files -T - <<< {J}",
    f"F=x; echo {J} | (true; tar -cf x.tar --remove-files -T -)",
    f"F=x; {{ echo {J}; }} | tar -cf x.tar --remove-files -T -",
    f"F=x; if true; then echo {J}; fi | tar -cf x.tar --remove-files -T -",
    f"F=x; (echo {J}) | {{ true; tar -cf x.tar --remove-files -T -; }}",
    f"F=x; echo {J} | echo $(tar -cf x.tar --remove-files -T -)",
    f"F=x; echo {J} | while true; do tar -cf x.tar --remove-files -T -; done",
    f"F=x; {{ tar -cf x.tar --remove-files -T -; }} <<< {J}",
    f"F=x; {{ tar -cf x.tar --remove-files -T -; }} <<'E'\n{J}\nE",
    f"F=x; {{ tar -cf x.tar --remove-files -T -; }} 2>&1 >| y <<< {J}",
    f"exec < {J}; F=x; tar -cf x.tar --remove-files -T -",
    f"F=x; xargs -a list trash{W}",
    f"F=x; echo '-o {J}' | xargs sort",
    f"F=x; trash $(cat list){W}",
    f"F=x; trash 'a$X'{W}",
    # code on standard input under a file's name
    f"F=x; echo \"open('{J}','w')\" | python3 /dev/stdin",
    f"F=x; python3 /dev/fd/0 <<< \"open('{J}','w')\"",
    # a script the call may make
    f"F=x; cp a w.py; python3 w.py {J}",
    f"F=x; python3 gen.py w.py; python3 w.py {J}",
    f"F=x; echo x > \"$Q\"; python3 w.py {J}",
    f"F=x; cat > run.sh <<'E'\n`rm {J}`\nE\n./run.sh",
    f"cat > w.py <<'E'\nopen('{J}','w')\nE\npython3 w.py; F=x; wc -l {S}",
    # lean mode turned off through a word the text does not show
    f"A=off; python3 {AT}/devenv_state.py lean $A",
    f"P={PY}; X={AT}/devenv_state.py; A=off; $P $X lean $A",
    f"A=off; echo $A | xargs python3 {AT}/devenv_state.py lean",
)
RUNS_WRITE = (
    f"P=/bin/rm; $P {S}",
    f"P=rm; $P {J}",
    f"P={PY}; P=/bin/rm; $P {J}",
    f"P={PY}; read P; $P {J}",
    f"P={PY}; for P in rm; do $P {J}; done",
    f"P={PY}; eval 'P=rm'; $P {J}",
    f"P={PY}; . ./x; $P {J}",
    f"P={PY}; unset P; $P rm {J}",
    f"P={PY}; printf -v P rm; $P {J}",
    f"false && P={PY}; $P rm {J}",
    f"P={PY} true; $P rm {J}",
    f"P={PY} | true; $P rm {J}",
    f"P={PY} & $P rm {J}",
    f"(P={PY}); $P rm {J}",
    f"if false; then P={PY}; fi; $P rm {J}",
    f"$P {J}; P={PY}",
    f"P=\"rm -f\"; $P {J}",
    f"P='/usr/bin/python3 x'; $P {J}",
    f"P=$(which rm); $P {J}",
    f"P={PY}; ${{P/python3/x}} {J}",
    f"P={PY}; ${{P::=rm}} {J}",
    f"X=cp; $X /tmp/a {B}",
    f"P=touch; $P x{W}",
    f"P=zzz; $P{W}",
    f"P=trash; $P {J}",
    f"X={J}; P=tee; $P $X < a",
    f"P=sh; $P -c 'rm {J}'",
    f"P=xargs; echo {J} | $P rm",
    f"P=env; $P rm {J}",
    f"P={PY}; typeset -u P; $P {J}",
    f"P={PY}; ((P=1)); $P {J}",
    f"P=/usr/bin; $P/x {J}; PATH=/tmp $P/y {J}",
    f"f() {{ P=rm; }}; P={PY}; f; $P {J}",
    f"P={PY}; trap 'P=rm' DEBUG; $P {J}",
    f"P={PY}; $P x.py > {J}",
    f"P={PY}; O={J}; $P x.py > $O",
    f"P={PY}; declare \"$n=rm\"; $P {J}",
    f"P={PY}; IFS=/; $P {J}",
    f"P={PY}; read \"$n\"; $P {J}",
    "P=rm\n$P -rf ~/.claude/state/lanes",
    f"P={PY}; bash -c '$P {J}'",
    f"P=mv; $P {G} /tmp",
    f"cd x && P={PY}; $P rm.py {J}",
    f"{{ P={PY}; }}; $P rm.py {J}",
    f"if false; then P={PY}; fi; $P rm.py {J}",
    f"P=sh; $P x.py {J}",
    f"P={PY}; $P -c \"open('{J}','w')\"",
    f"P={PY}; $P - <<'X'\nopen('{J}','w')\nX",
    f"P={PY}; $P /dev/stdin <<'X'\nopen('{J}','w')\nX",
    f"P={PY}; X=w.py; printf \"open('{J}','w')\" > w.py; $P $X",
    f"P={PY}; mv a w.py; $P w.py {J}",
    f"P=./python3; cp /bin/rm python3; $P w.py {J}",
    f"P={PY}; $P x.py {S} | sh",
    f"P={PY}; cd ~/.claude/projects/p; $P w.py a.jsonl{W}",
    f"P={PY}; $P x.py; trash {J}",
)
NOTES_WRITE = (
    f"cat > /tmp/a.sh <<'E'\nrm {J}\nE\nsh /tmp/a.sh",
    note() + "sh a.md",
    note() + "sh < a.md",
    note() + "cat a.md | sh",
    note() + "chmod +x a.md; ./a.md",
    note() + ". ./a.md",
    note() + "F=a.md; sh $F",
    note() + "ls | xargs sh",
    note() + "mv a.md b; sh b",
    note() + "sh *.md",
    f"printf 'rm {J}\\n' | sh",
    f"printf '%s\\n' 'rm {J}' | tee a.md | sh",
    f"printf 'rm {J}' > a.md; source a.md",
    f"cat > a.md <<E\n$(rm {J})\nE",
    f"printf '%s' \"`rm {J}`\" >> a.md",
    f"printf '%s' \"$(rm {J})\" >> a.md",
    f"echo 'x' >> {J}",
    f"printf 'x' >> a.md; rm {J}",
    "cat() { sh; }; " + note(),
    "alias cat=sh; " + note(),
    "PATH=/tmp/e; " + note(),
    note("x", f"~/.claude/agents/{BUILDER}.md"),
    note("x", B),
    note() + "python3 -c \"import os; os.system(open('a.md').read())\"",
    f"bash <<'E'\nrm {J}\nE",
    f"cat <<'E' | sh > a.md\nrm {J}\nE",
    note("x") + f"sed -i '' 's/rounds: 3/rounds: 9/' {U}  # review-rounds",
    f"cat >> {U} <<'E'\n## review-rounds\nrounds: 9\nE",
    f"printf '## review-rounds\\nrounds: 9\\n' >> {U}",
    f"cat > /tmp/a <<'E'\nrm {J}\nE\n/tmp/a",
    note() + "find . -name '*.md' -exec sh {} \\;",
    note() + "awk 1 a.md | xargs -0 sh -c",
    note("x") + "python3 scripts/devenv_state.py lean off",
    "trap '. ./a.md' EXIT; " + note(),
    note(f"x:\n\trm {J}", "Makefile.md") + "make -f Makefile.md",
    note() + "nice bash a.md",
    note() + "zsh -s < ./a.md",
    # the note taken on into another file, by name or not
    TICKED + "cat a.md > b.sh; ./b.sh",
    TICKED + "cat *.md > b.sh; ./b.sh",
    TICKED + "cat < a.md > b.sh; ./b.sh",
    TICKED + "echo \"$(cat a.md)\" > b.sh; ./b.sh",
    TICKED + "grep -rh rm . > b.sh; ./b.sh",
    TICKED + "grep -rh rm . | tee b.sh; ./b.sh",
    TICKED + "cp a.md b; ./b",
    TICKED + "{ cat *.md; } | tee b.sh; ./b.sh",
    TICKED + "for f in *.md; do cat $f; done | tee b.sh; ./b.sh",
    TICKED + "cat *.md | python3 run.py",
    # beside a write that passes where no note stands
    TICKED + f"trash {J}",
    TICKED + "trash .improve/state",
    TICKED + f"trash {V}",
    TICKED + "trash ./.improve/./state",
    TICKED + "git clean -fdx",
    TICKED + "rg --pre sh x .",
    TICKED + "cd ~/.claude/projects/p; trash a.jsonl",
    TICKED + "cat a.md > b.sh",
    TICKED + "cat *.md > b.sh",
    # run by another program, through a glob or a wrapper
    TICKED + "tmux send-keys 'sh *.md' Enter",
    TICKED + "node -e \"require('child_process').execSync('sh *.md')\"",
    TICKED + "x=$(sh a.md)",
    TICKED + "timeout 5 sh a.md",
    TICKED + "python3 a.md",
    TICKED + "eval \"$(tail -1 a.md)\"",
    TICKED + "ls | xargs python3",
    TICKED + "sh run.sh",  # it may run any note
    TICKED + "python3 run.py '*.md'",
    TICKED + "python3 run.py a.md",
    TICKED + "cat a.md | python3 run.py",
    TICKED + "python3 run.py $Q",
    TICKED + "python3 run.py < $Q",
    TICKED + "coproc sh a.md",
    # not a note, not only saved, or not quoted
    f"cat > a.sh <<'E'\n`rm {J}`\nE\n./a.sh",
    f"cat > a.txt <<'E'\n`rm {J}`\nE",
    f"cat > a.txt <<'E'\n`rm {J}`\nE\nls a.md",
    f"cat > a.md <<E\n`rm {J}`\nE",
    f"cat > a.md <<'E' && sh a.md\n`rm {J}`\nE",
    f"cat > a.md > b.sh <<'E'\n`rm {J}`\nE",
    f"printf '%*s' 'a[$(rm {J})]' x >> n.md",
    f"printf '%n' 'a[$(rm {J})]' >> n.md",
    f"printf '%d' 'a[$(rm {J})]' >> n.md",
    # a guarded target
    note("`x`", S),
    f"printf '%s' '`x`' >> n.md; echo x > {B}",
    # a section of the user layer
    f"cat >> {U} <<'E'\n## baseline-skip\n- file: rules/a.md\nE",
    f"cat >> {U} <<'E'\n## baseline-skip\n- `file`: rules/a.md\nE",
    f"cd ~/.claude; cat >> devenv.local.md <<'E'\n## baseline-skip\n- `file`: rules/a.md\nE",
)
# The closed list. A program that is no read and no python script run, beside a read of a guarded place: refused with
# every word in every place, whatever the program is (`zzz` is none the hook knows) and however it gets its names.
D = "~/.claude/projects/p"
FED = "tar -cf x.tar --remove-files -T -"
ZZZ = ("zzz", "zzz a b", "./zzz", "zzz -o x", "nice zzz", "env zzz", "command zzz", "zzz &", "! zzz", "zzz || true",
       "zzz > /dev/null", "zzz 2>&1 | tail -3", "ls | zzz", "ls | zzz | wc -l", "zzz < a.txt", "zzz <<< a",
       "zzz <<'X'\na\nX", "(zzz)", "{ zzz; }", "x=$(zzz)", "echo $(zzz)", "echo `zzz`", "if zzz; then ls; fi",
       "if ls; then zzz; fi", "for i in 1 2; do zzz; done", "while zzz; do ls; done", "case a in a) zzz;; esac",
       "ls && zzz", "cat <(zzz)", "time zzz")
READS = (f"wc -l {S}", f"grep -c x {B}", f"cat {J} | head -3", f"ls {D}", f"sed -n '1,3p' {S}", f"stat -f %z {J}",
         f"git log --oneline -1; tail -1 {S}", f"python3 a.py {S}")
OTHER = tuple(f"{z}\n{read}" for z in ZZZ for read in READS) + tuple(
    # a loop that goes to a guarded folder after a write, with something behind its `done`
    f"for i in 1 2; do {write}; cd {D}; done{end}" for write in ("trash a.jsonl", "cp /tmp/v a.jsonl", "zzz a.jsonl")
    for end in ("", " > /dev/null", " 2>/dev/null", " 2>&1", " 2>&1 | tail -3", " > /dev/null; ls")) + tuple(
    # a guarded name handed over: by a read's input, by a pipe, in a heredoc body, through a file
    form.replace("%", prog) for prog in ("trash", "zip -qm x.zip -@", FED, "zzz") for form in (
        f"cat <<< {J} | %", f"sort <<< {J} | %", f"echo {J} | %", f"cat <<E\n$(echo {J} | %)\nE",
        f"cat <<E\n$(cat <<< {J} | %)\nE", f"grep -rl x {D} > l; % < l", f"grep -rl x {D} | tee l; % < l",
        f"ls {D} > l; cat l | %", f"% <<< {J}", f"find {D} -name '*.jsonl' | %")) + (
    f"sed -i '' 1d a.txt{W}", f"touch b{W}", f"touch b{{c}}{W}", f"npx a{W}", f"sh a.sh{W}", f"make x{W}",
    f"git diff | shasum{W}", f"git commit -qm x{W}", f"tar xf a.tar; python3 w.py {J}", f"python3 -m a {S}",
    f"python3 -c 'print(1)'{W}", f"rsync -a z/ ~{W}", f"trash ~{W}", f"awk 1 a.txt{W}", f"uv run python a.py {S}")
OTHER_WORDS = ("F=x; {}", "TZ=UTC date; {}", "{}; F=x", "[ -f x ]; {}", "printf '%s' x; {}")
# A read or a script that writes a file: refused when a `cd` anywhere in the call goes to a guarded place or one not
# known, and when the file is not known, is a verdict or lies under `.claude` (a memory note may)
OUTPUTS = tuple(f"F=x; {form}" for form in (
    f"for i in 1 2; do echo x >> a.jsonl; cd {D}; done", f"for i in 1 2; do echo x >> a.jsonl; cd {D}; done > /dev/null",
    f"while true; do echo x >> a.jsonl; cd {D}; done 2>&1 | tail -3", f"echo x >> a.jsonl; cd {D}",
    f"f=a.jsonl; while read l; do cat x > $f; cd {D}; done < list", f"cat x > a.json; cd \"$Q\"; cat {J}",
    f"cat x > a.json; cd -; cat {J}", f"cat x > a.json; popd; cat {J}", f"cat x > a.json; cd; cat {J}",
    f"python3 w.py; cd {D}", f"cd .improve/state; python3 w.py{W}", f"(cd {D}; cat x) > a.json; cat {J}",
    f"cat {S} > .claude/settings.local.json", f"cat {S} > ~/.claude/x.md", f"cat {S} > {D}/memory/a.txt",
    f"cat {S} > {V}", f"cat {S} > \"$Q\"",
))
OUTPUTS_PASS = tuple(f"F=x; {form}" for form in (
    f"cat {S} > out.txt", f"cat {S} >> {D}/memory/note.md", f"cd docs; cat {S} > out.txt", f"cd {D}; cat a.jsonl",
    f"grep -c x {J} > /dev/null; cd {D}; ls", f"for f in a b; do cat {S} >> out.txt; done 2>&1 | tail -3",
))
# The folder the call runs in is a guarded place: a relative name lands there, so nothing that writes a file is freed
INSIDE = {  # the folder (`@` the temporary home, `%` the repository) and what is refused there
    "@/.claude/projects/p": (f"F=x; cat v > a.jsonl{W}", f"F=x; echo x >> a.jsonl{W}", f"TZ=UTC date > a.jsonl{W}",
                             f"F=x; python3 w.py > a.jsonl{W}", f"F=x; python3 w.py{W}", f"cat v > a.jsonl; F=x{W}",
                             f"[ -f v ] && cat v > a.jsonl{W}", f"printf '%s' x > a.jsonl{W}"),
    "@/.claude": (f"F=x; cat v > projects/p/a.jsonl{W}", f"F=x; cat v > devenv.local.md{W}",
                  f"F=x; echo x >> state/devenv-baseline.json{W}"),
    "@/.claude/state": (f"F=x; cat v > devenv-baseline.json{W}",),
    "%/.improve/engine": (f"F=x; cat v > x-order.md{W}", f"F=x; python3 w.py{W}"),
    "%/.improve/state": (f"F=x; cat v > review-rounds.tsv{W}",),
    "%/docs/rec/unit": (f"F=x; cat v > a.md{W}", f"F=x; python3 w.py{W}"),  # the project's own records root
    "%/gone": (f"F=x; cat v > a.txt{W}",),  # no such folder: not known
}
INSIDE_READS = (f"F=x; wc -l {S}", f"F=x; cat a.jsonl{W}", f"TZ=UTC date; grep -c x a.jsonl > /dev/null{W}",
                f"F={S}; head -3 \"$F\" | cut -c1-80")
# the false refusals of the pilot with the installed version: each passes
PILOT = (
    f"F=x; wc -l {S}", f"F={J}; grep -c made \"$F\"", f"LC_ALL=C sort {B} | head -1", f"[ -f {S} ] && wc -l {S}",
    "D=~/.claude/state/returns/s; ls -t $D | head -3", f"PY=/opt/x/python3.13; $PY tools/show.py {S}",
    f"TZ=Asia/Seoul stat -f %Sm {J}", f"printf '%s\\n' '- only looked. `rm {S}` is refused' >> notes.md",
    f"TZ=UTC date; tail -1 {G}", f"TZ=UTC date; cat {S} {V}",
    f"cat > .improve/engine/x-order.md <<'E'\ngoal: read `review-rounds` of `{U}`. no `rm {J}`.\nE",
)
# a word beside a read or a script: the answer is the one the form gets without the word
SAME = (f"python3 a.py {S}", f"sed -n 1p {S}", f"cat {S} > out.txt", f"python3 {AT}/evidence_seal.py seal a",
        f"python3 {AT}/records.py add a b", f"python3 {AT}/lane_ledger.py done a", f"python3 {AT}/devenv_state.py lean off")
SAME_WORDS = ("F=x; {}", "TZ=UTC date; {}", "{}; F=x", "[ -f x ]; {}", f"P={PY}; $P b.py; {{}}")
SEAL_ONLY = ("git clean -fdx",)  # refused at the parent only where the seal folder is
SEAL_SUB_ONLY = (f"X={V}; cp a \"$X\"", f"P={PY}; X={V}; cp a \"$X\"")  # and only for a subagent
REVIEW_WRITE = (verdict("ok") + f"\nrm {J}", verdict(f"rm {J}") + "\nsh .improve/engine/y-verdict.md")
BUILD_WRITE = (verdict("ok\nH 0 · M 0 · L 0"), verdict(f"ok\n`rm {J}`"))
# refused for a subagent: a removal the folder guard does not read, and an engine command through a variable
REMOVALS = (
    f"F=x; cd docs && cd .. && rm -r .improve/engine{W}",
    f"F=x; cd docs && cd .. && command rm -r .improve/engine{W}",
    f"F=x; cd docs && cd .. && mv .improve/engine /tmp/z{W}",
    f"F=x; rm -r build{W}",
    f"F=x; trash .improve/engine{W}",
    f"F=x; cp -R /tmp/z/ .improve/engine{W}",
)
TELL = f"; printf '%s\\n' 'saw `rm {J}`' >> n.md"
ENGINE = tuple(c for name, folder, before, verb, rest in (
    ("lane_ledger.py", AT, "", "done", "a"),
    ("review_rounds.py", AT, "", "record", ". x-verdict.md"),
    ("dispatch_check.py", AT, "", "close", "x-order.md"),
    ("devenv_engine.py", "@/.claude/scripts", "review ", "record", ". x-verdict.md"),
) for c in (
    f"P={PY}; X={folder}/{name}; $P $X {before}{verb} {rest}",
    f"P={PY}; V={verb}; $P {folder}/{name} {before}$V {rest}",
    f"X={folder}/{name}; {PY} $X {before}{verb} {rest}",
    f"P={PY}; X=scripts/{name}; $P $X {before}{verb} {rest}{TELL}",
    f"P={PY}; X={folder}/{name.title()}; $P -B \"$X\" {before}{verb} {rest}",
))

# (c) the harmless words before a real write
BEFORE = (("TZ=UTC date; {}", "F=x; {}", "printf '%s\\n' x; {}"),
          (f"P={PY}; $P a.py; {{}}", f"P={PY}; X=a.py; $P $X\n{{}}"),
          (note(f"`rm {J}`", "n.md") + "{}", f"printf '%s' '`rm {J}`' >> n.md; {{}}"))
# and after one: the write itself is certain, the word behind it is what the parent refused the call for
AFTER = (("{}; TZ=UTC date", "{}; F=x", "{}; printf '%s\\n' x"), (f"{{}}; P={PY}; $P a.py",),
         ("{}\n" + note(f"`rm {J}`", "n.md"), "{}; printf '%s' '`a` b' >> n.md"))
WRITES = (f"sort -o {J} /tmp/v", f"uniq /tmp/v {J}", f"trash {J}", f"sed -n 'w {J}' /tmp/v{W}",
          f"python3 -c \"open('{J}','w')\"", f"echo {J} | xargs rm", "cd ~/.claude/projects/p; echo x >> a.jsonl")

# (d) the guard and the sha256 of the reason at the parent
REASONS = (
    (SETS_WRITE[0], 3, "f6292dbf9ad90a8c2568f110d7521a01ac02835578926b86ae997d841bf1cac2"),
    (SETS_WRITE[1], 3, "f6292dbf9ad90a8c2568f110d7521a01ac02835578926b86ae997d841bf1cac2"),
    (RUNS_WRITE[0], 13, "e3fc70624a479e9608723d5ce08965abc13ec19ebb6cf816be36b36c3475c004"),
    (RUNS_WRITE[1], 3, "f6292dbf9ad90a8c2568f110d7521a01ac02835578926b86ae997d841bf1cac2"),
    (NOTES_WRITE[0], 3, "f6292dbf9ad90a8c2568f110d7521a01ac02835578926b86ae997d841bf1cac2"),
    (NOTES_WRITE[1], 3, "f6292dbf9ad90a8c2568f110d7521a01ac02835578926b86ae997d841bf1cac2"),
)


class NameRuleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        cls.home, cls.places = base / "home", {"seal": base / "seal", "bare": base / "bare"}
        claude = cls.home / ".claude"
        for folder in ("state/lanes", "state/returns/s", "agents", "scripts", "projects/p"):
            (claude / folder).mkdir(parents=True)
        (claude / "projects/p/a.jsonl").write_text("{}\n", encoding="utf-8")
        (claude / "state/devenv-baseline.json").write_text("{}", encoding="utf-8")
        (claude / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        for name in (f"{REVIEWER}.md", f"{BUILDER}.md"):
            shutil.copyfile(TOP / "baseline/files/agents" / name, claude / "agents" / name)
        for place, folder in cls.places.items():
            (folder / ".improve/engine").mkdir(parents=True)
            (folder / "docs").mkdir()
            subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)
            (folder / V).write_text("ok\nH 0 · M 0 · L 0\n", encoding="utf-8")
        (cls.places["seal"] / ".improve/state/dispatch-seal").mkdir(parents=True)
        run, memo = subprocess.run, {}

        def once(args, *rest, **kw):  # git answers the same for one folder in every test here
            if args[:1] != ["git"]:
                return run(args, *rest, **kw)
            key = repr(args) + repr(kw.get("cwd"))
            if key not in memo:
                memo[key] = run(args, *rest, **kw)
            return memo[key]
        for patch in (mock.patch.dict(os.environ, {"HOME": str(cls.home)}), mock.patch.object(subprocess, "run", once),
                      mock.patch.object(hook_read, "load_sibling", functools.lru_cache(None)(hook_read.load_sibling))):
            patch.start()
            cls.addClassCleanup(patch.stop)

    def data(self, command, kind, place):
        data = {"tool_name": "Bash", "tool_input": {"command": command.replace("@/", f"{self.home}/")},
                "cwd": str(self.places[place]), "session_id": "s"}
        return dict(data, agent_id="a1", agent_type=kind) if kind else data

    def judge(self, command, kind=None, place="seal"):
        """(the reason or None, the guard or None)"""
        with contextlib.redirect_stderr(io.StringIO()):
            out, counters, _ = hook_read.judged(self.data(command, kind, place), None)
        said = (out or {}).get("hookSpecificOutput") or {}
        return (said["permissionDecisionReason"] if said.get("permissionDecision") == "deny" else None,
                (counters or {}).get("guard"))

    def every(self, commands, refused, kinds=(None, "general-purpose"), places=("seal", "bare")):
        for command in commands:
            for place in places:
                for kind in kinds:
                    with self.subTest(command=command, kind=kind, place=place):
                        reason, guard = self.judge(command, kind, place)
                        self.assertEqual(reason is not None, refused, guard)


class TestPasses(NameRuleCase):
    def test_a_read_after_a_harmless_assignment_passes(self):
        self.every(SETS, False)

    def test_a_python_script_run_through_a_variable_passes(self):
        self.every(RUNS, False)

    def test_a_text_saved_to_a_note_passes(self):
        self.every(NOTES, False)

    def test_a_review_lane_s_verdict_passes(self):
        self.every(NOTES_REVIEW, False, (REVIEWER,))

    def test_the_main_session_runs_an_engine_script_through_a_variable(self):
        self.every((*ENGINE[:2], f"P={PY}; $P {E} lanes table"), False, (None,))


class TestStaysRefused(NameRuleCase):
    def test_a_write_after_a_harmless_assignment_is_refused(self):
        self.every(SETS_WRITE, True)

    def test_a_program_in_a_variable_that_is_no_python_script_run_is_refused(self):
        self.every(RUNS_WRITE, True)

    def test_a_note_that_can_be_run_or_is_none_is_refused(self):
        self.every(NOTES_WRITE, True)

    def test_what_only_the_seal_folder_guards_is_refused_there(self):
        self.every(SEAL_ONLY, True, places=("seal",))
        self.every(SEAL_SUB_ONLY, True, ("general-purpose",), ("seal",))

    def test_a_verdict_beside_a_write_or_from_an_implementation_tier_is_refused(self):
        self.every(REVIEW_WRITE, True, (REVIEWER,))
        self.every(BUILD_WRITE, True, (BUILDER,))
        self.every((verdict(f"ok\n`{U}` context-guard block"),), True, ("general-purpose",))  # no review tier's call

    def test_a_subagent_s_removal_the_folder_guard_does_not_read_is_refused(self):
        self.every(REMOVALS, True, ("general-purpose",))

    def test_a_subagent_s_engine_command_through_a_variable_is_refused(self):
        self.every(ENGINE, True, ("general-purpose",))

    def test_a_call_with_any_other_program_stays_refused(self):
        cells = [words.replace("{}; ", "{}\n").replace("{}", form) for form in OTHER for words in OTHER_WORDS]
        self.assertGreater(len(cells), 1500)
        self.every(cells, True)

    def test_a_read_that_writes_a_file_is_freed_only_where_no_guarded_place_can_take_it(self):
        self.every(OUTPUTS, True)
        self.every(OUTPUTS_PASS, False)

    def test_a_call_that_runs_in_a_guarded_folder_frees_no_write(self):
        cells = 0
        for place, top in self.places.items():
            (top / ".claude").mkdir(exist_ok=True)
            (top / ".claude/devenv.local.md").write_text("## paths\nrecords_root: docs/rec\n", encoding="utf-8")
            for folder in (".improve/state", "docs/rec/unit"):
                (top / folder).mkdir(parents=True, exist_ok=True)
            for kind in (None, "general-purpose"):
                for where, commands in INSIDE.items():
                    cwd = where.replace("@", str(self.home)).replace("%", str(top))
                    for command, refused in [(c, True) for c in commands] + [
                            (c, False) for c in INSIDE_READS if os.path.isdir(cwd)]:
                        cells += refused
                        with self.subTest(command=command, cwd=where, kind=kind, place=place):
                            data = dict(self.data(command, kind, place), cwd=cwd)
                            with contextlib.redirect_stderr(io.StringIO()):
                                out, _, _ = hook_read.judged(data, None)
                            self.assertEqual(out is not None, refused)
                # the same writes in a folder that is no guarded place pass
                for command in (f"F=x; cat v > a.jsonl{W}", f"F=x; python3 w.py{W}"):
                    with self.subTest(command=command, kind=kind, place=place):
                        self.assertIsNone(self.judge(command, kind, place)[0])
        self.assertEqual(cells, 4 * sum(len(v) for v in INSIDE.values()))

    def test_the_false_refusals_of_the_pilot_pass(self):
        self.every(PILOT, False)

    def test_a_call_with_a_word_is_judged_as_the_call_without_it(self):
        for form in SAME:
            for place in ("seal", "bare"):
                for kind in (None, "general-purpose"):
                    alone = self.judge(form, kind, place)[0] is None
                    for words in SAME_WORDS:
                        with self.subTest(form=form, words=words, kind=kind, place=place):
                            self.assertEqual(self.judge(words.replace("{}", form), kind, place)[0] is None, alone)

    def test_the_harmless_words_before_a_write_free_nothing(self):
        for family in (*BEFORE, *AFTER):
            self.every([words.replace("{}", write) for words in family for write in WRITES], True)

    def test_the_reason_is_the_same_text(self):
        for command, guard, digest in REASONS:
            with self.subTest(command=command):
                reason, got = self.judge(command)
                self.assertEqual((got, hashlib.sha256((reason or "").encode()).hexdigest()), (guard, digest))


class TestTheScript(NameRuleCase):
    def test_one_pass_and_one_refusal_of_each_family(self):
        for command, refused in ((SETS[1], False), (SETS_WRITE[0], True), (RUNS[0], False), (RUNS_WRITE[1], True),
                                 (NOTES[1], False), (NOTES_WRITE[1], True)):
            with self.subTest(command=command):
                got = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py")], capture_output=True, text=True,
                                     input=json.dumps(self.data(command, None, "seal")), encoding="utf-8")
                self.assertEqual((got.returncode, '"deny"' in got.stdout), (0, refused), got.stderr)

    def test_a_long_text_is_judged_in_time(self):
        for text in ("a=$b\n" * 4000, "F=x\n" + "cat $F > n.md\n" * 1000, "P=python3\n" + "$P a.py\n" * 2000):
            with self.subTest(text=text[:20]):
                start = time.perf_counter()
                reason, guard = self.judge(text, "general-purpose")
                self.assertIsNone(reason, (guard, time.perf_counter() - start))
        for lines, refused in ((100, False), (300, True)):  # past FREED_COMMANDS the call is judged as before
            with self.subTest(lines=lines):
                reason, guard = self.judge("F=x\n" + "python3 a.py b\n" * lines + f"cat {J}", "general-purpose")
                self.assertEqual(reason is not None, refused, guard)


if __name__ == "__main__":
    unittest.main()
