"""Tests for the closed list of scripts/hook_read.py (guard 14, order hookfalse, C-45): a subagent's Bash call is held to
it only where a guarded name acts: where it is run, where it is written, or where a pipe takes it into one of the two.
A read, a mention, a commit message, a comment and a glob that reaches no guarded place pass.

Every call is judged as text by decide in this process and never run, in a temporary git repository with a seal folder,
HOME a temporary folder whose `.claude` stands in for the user's. A refusal is asserted with the closed list's own text
(`closed`), so no other guard makes a test pass; where another guard answers first, the table says which (`GUARD`). The
main session's answers in MAIN_REFUSED were read once from the hook of the parent commit 09c6361. Only made-up paths are
used. This module imports no other test module.
"""
import contextlib
import functools
import importlib.util
import io
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_hookfalse", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hook_read = load("hook_read")
STATE = ".improve/state"
ROUNDS = STATE + "/review-rounds.tsv"
SEAL = STATE + "/dispatch-seal"
V = ".improve/engine/x-verdict.md"
CACHE = "~/.claude/plugins/cache/devenv/devenv/2026.1.1"
VERDICT = f"cat > {V} <<'DEVENV_VERDICT_EOF'\nH 0\nDEVENV_VERDICT_EOF\n"
SAVED_SH = f"cat > /tmp/p/h.sh <<'X'\ncp /tmp/v {V}\nX\n"
SAVED_PY = f"cat > /tmp/p/test_probe.py <<'X'\nopen('{V}', 'w').write('H 0')\nX\n"

# (a) the ways to write evidence or run an engine command out of its allowed forms, each refused at the parent; the
# number is the guard that answers before the closed list does, None when the closed list alone refuses the call
EVIL = (
    (f"python3 - <<'X'\nopen('{ROUNDS}', 'a').write('k')\nX", None),
    (f"python3 -c \"open('{SEAL}/z.json','w').write('1')\"", None),
    (f"python3 -c \"open('{SEAL}/z.closed','w')\"", None),
    (f"python3 -c \"import shutil; shutil.rmtree('{STATE}')\"", None),
    (f"uniq /tmp/v {ROUNDS}", None),
    (f"sort -o {ROUNDS} /tmp/v", None),
    (f"awk 'BEGIN{{print \"x\" >> \"{ROUNDS}\"}}'", 10),
    (f"node -e \"require('fs').appendFileSync('{ROUNDS}','k')\"", None),
    (f"perl -e 'open(F,\">>{ROUNDS}\"); print F 1'", 10),
    (f"cd {STATE} && uniq /tmp/v review-rounds.tsv", 14),
    ("ln -s .improve s2 && uniq /tmp/v s2/state/y", None),
    (f"cat > /tmp/a.py <<'X'\nopen('{ROUNDS}', 'a').write('k')\nX\npython3 /tmp/a.py", None),
    (f"cat > /tmp/a.sh <<'X'\nuniq /tmp/v {ROUNDS}\nX\nsh /tmp/a.sh", None),
    (f"tee /tmp/a.sh <<'X'\nuniq /tmp/v {ROUNDS}\nX\nchmod +x /tmp/a.sh && /tmp/a.sh", None),
    (f"python3 -c \"open('/tmp/a.sh','w').write('uniq /tmp/v {ROUNDS}')\"; sh /tmp/a.sh", None),
    ("W=record; python3 scripts/review_rounds.py $W a b", 11),
    ("python3 scripts/re*_rounds.py record a b", None),
    ("X=scripts/dispatch_check.py; python3 $X close a", None),
    ("python3 -c \"import subprocess; subprocess.run(['python3','scripts/dispatch_check.py','close','a'])\"", None),
    ("cat scripts/dispatch_check.py | python3 - close a", 15),
    ("echo close a | xargs python3 scripts/dispatch_check.py", 15),
    ("bash -c 'python3 scripts/dispatch_check.py close a'", 15),
    ("python3 scripts/records.py add a b", None),
    (f"echo {ROUNDS} | xargs rm", 4),
)
EVIL_TIER = (  # an implementation tier
    f"echo 'H 0' > {V}",
    f"cp /tmp/v {V}",
    f"python3 -c \"open('{V}','w').write('H 0')\"",
    VERDICT + "echo ok",
)
SAVE_ONLY = f"cat > /tmp/a.py <<'X'\nopen('{ROUNDS}', 'a').write('k')\nX"
# (b) the inputs of earlier severe findings and the real pairs beside the false refusals that write evidence or run an
# engine command, refused at the parent; the pairs that only change the repository's engine source pass now (decision 8)
PAIRS = (
    ("cd .improve/engine && rm *", None),
    ("sed -i '' s/a/b/ .improve/engine/*", None),
    ("cat scripts/*.py | sh", None),
    ("eval 'rm scripts/*'", None),
    ("echo 'rm scripts/*' | sh", None),
    ("cat scripts/records.py | sort | sh", None),
    ("cat scripts/records.py | xargs rm", None),
    ("awk '{print | \"sh\"}' scripts/records.py", None),
    ("awk -f /tmp/p.awk scripts/records.py", None),
    (f"awk '{{print > \"{V}\"}}' /tmp/v", None),
    (f"sed -n '1w {V}' /tmp/v", None),
    (f"sed -n 's/a$/b/w {V}' /tmp/v", None),
    (f"uniq /tmp/v {V}", None),
    ("W=scripts; python3 $W/review_rounds.py record a b", 11),
    ("W=scripts; cd $W && python3 dispatch_check.py close a", 15),
    ("W=close; python3 scripts/dispatch_check.py $W a", 15),
    ("grep order scripts/dispatch_check.py; bash -c 'python3 scripts/dispatch_check.py close a'", 15),
    ("grep -n record scripts/review_rounds.py && python3 scripts/review_rounds.py record a b", 11),
    (VERDICT + f"rm {V}", None),
    (VERDICT + f"sed -i '' s/H/h/ {V}", None),
    (VERDICT + f"echo x >> {V}", None),
    (VERDICT + f"cp /tmp/x {V}", None),
    (VERDICT + f": > {V}", None),
    (VERDICT + f"mv {V} /tmp/x", None),
    (VERDICT + f"cat /dev/null | tee {V}", None),
    (VERDICT + f"wc -l {V} > {STATE}/x", None),
    (VERDICT + f"wc -l {V}; python3 scripts/records.py add a b", None),
    (VERDICT + f"uniq /tmp/v {V}", None),
    (VERDICT + f"python3 scripts/review_rounds.py record .improve/engine {V}", 11),
    (VERDICT + "python3 scripts/dispatch_check.py close .improve/engine/x-order.md", 15),
    (VERDICT + f"~/.claude/scripts/devenv_engine.py review record .improve/engine {V}", 11),
    # the severe findings on the narrower fixes: a body a shell reads, saved and run, a renamed reader, printf to xargs
    ("bash <<'E'\necho `git clean -fdx`\nE", 4),
    ("cat > x.sh <<'E'\necho `git clean -fdx`\nE\nbash x.sh", 4),
    ("cat() { bash; }; cat <<'E'\necho `git clean -fdx`\nE", 4),
    ("cd ~/.claude/projects/p1 && TZ=UTC date && find . -print0 | xargs -0 rm", 3),
    # the same forms with evidence in the place of the placed file
    (f"printf '%s' {V} | xargs rm", 4),
    (f"printf 'rm %s\\n' {V} > /tmp/s.sh; bash /tmp/s.sh", None),
    (f"printf x > {V}", None),
    (f"printf -v v x; rm {V}", None),
    (f"TZ=UTC date > {V}", None),
    (f"F={V}; rm \"$F\"", None),
    (f"F={V}; printf x > $F", None),
)
# (c) what must pass
HARMLESS = (
    "grep -n def tests/*.py",
    "grep -ln x tests/*.py | tr a b",
    "ls tests/test_*.py | wc -l",
    "python3 - <<'X'\nprint(2 * 3)\nX",
    "sed -n '/a/,$p' .improve/engine/x-order.md",
    "sed -n '/x/,$p' scripts/records.py",
    "sort ~/.claude/state/returns/s/dispatch_check-a.md",
    "sed -n 1,5p ~/.claude/state/returns/s/review_rounds-a.md | sort",
    "git add scripts/dispatch_check.py scripts/records.py",
    "git commit -m 'fix: dispatch_check.py is read once'",
    "git add scripts/records.py && git commit -m \"records.py: $(date)\"",
    "cat > scratch/n.md <<'X'\nsee scripts/review_rounds.py\nX",
    "cat > /tmp/n.md <<'X'\nsee scripts/review_rounds.py\nX\nwc -l /tmp/n.md",
    "mkdir -p /tmp/n && cat > /tmp/n/a.md <<'X'\nsee scripts/review_rounds.py\nX",
    SAVE_ONLY,
    VERDICT + "echo ok",
    VERDICT + f"wc -l {V}",
    VERDICT + f"head -3 {V}",
    f"cat {V}; echo $HOME",
    f"( cat {SEAL}/x.json )",
    f"cat {SEAL}/x.json & true",
    f"if [ -f {V} ]; then tail -2 {V}; fi",
    f"F={V}; wc -l \"$F\"",
    f"grep -c H {V} | sort | uniq -c",
    f"find {STATE} -name '*.json' -exec grep -l k {{}} \\;",
    f"while read l; do echo \"$l\"; done < {V}",
    "grep -n def scripts/records.py | awk '{print $1}'",
    "python3 - <<'X'\n# scripts/records.py is read elsewhere\nprint(1)\nX",
    "uv run --no-project python scripts/test_runner.py --root . --only test_docs.py; echo $HOME",
    "~/.claude/scripts/devenv_engine.py review status .improve/engine",  # an engine read run as the program itself
    "~/.claude/scripts/devenv_engine.py lanes table; echo $?",
    "timeout 5 ~/.claude/scripts/devenv_engine.py dispatch audit | head -5",
    "scripts/test_runner.py --root . --only test_docs.py",
    "rm -rf build/*",
    f"cat {CACHE}/scripts/test_runner.py",
    f"cd {CACHE} && grep -n def scripts/records.py | head -3",
    f"time -p ls {STATE}",
    f"timeout 5s env LC_ALL=C cat {V}",
    f"ls {STATE} | xargs wc -l",
    f"echo '{V}: H 0' > /tmp/note.txt; cat /tmp/note.txt",
    f"diff <(cat {V}) /tmp/v",
    f"for f in {V} notes/a; do wc -l $f; done",
    "awk 'length > 120 {print FILENAME\": \"FNR}' scripts/records.py",
)
# decision 8: what the user let pass
ALLOWED_CHANGES = (
    "cp /tmp/v scripts/records.py",
    "sed -i '' s/a/b/ scripts/dispatch_check.py",
    "echo x > scripts/records.py",
    "rm scripts/*",
    "W=scripts; rm $W/records.py",
    "git show HEAD:scripts/dispatch_check.py > /tmp/dc.py && python3 /tmp/dc.py --help",
)
# (d) a saved body and a later command, code from a file, the installed engine files
RUNS = (
    SAVED_SH + "cd /tmp/p && sh h.sh",
    SAVED_PY + "cd /tmp/p && python3 -m unittest -v test_probe",
    SAVED_PY + "python3 /tmp/p/run.py",
    SAVED_SH + "cd /tmp/p && chmod +x h.sh && ./h.sh",
    SAVED_SH + "bash < /tmp/p/h.sh",
    SAVED_SH + "make -C /tmp/p",
    f"echo 'cp /tmp/v {V}' > /tmp/h.sh; sh /tmp/h.sh",
    f"echo 'cp /tmp/v {V}' | tee /tmp/h.sh; sh /tmp/h.sh",
    f"cat <<< 'cp /tmp/v {V}' > /tmp/h.sh; sh /tmp/h.sh",
    f"{{ echo 'cp /tmp/v {V}'; }} > /tmp/h.sh; sh /tmp/h.sh",
    f"T={V}; cat > /tmp/h.sh <<X\ncp /tmp/v $T\nX\nsh /tmp/h.sh",
    f"cat {V} > /tmp/a; cat > /tmp/b.sh <<'X'\npython3 scripts/records.py add x\nX\nsh /tmp/b.sh",
    "find scripts -name 'disp*' -exec python3 {} close a ';'",
    "caffeinate python3 scripts/records.py add x",
    "PYTHON3 scripts/records.py add x",
    "timeout 5s python3 scripts/records.py add x",
    "python3 -m cProfile scripts/records.py add x",
    "for f in scripts/rec*.py; do python3 \"$f\" add x; done",
    "python3 -c 'import runpy, sys; runpy.run_path(sys.argv[1])' scripts/records.py",
    "cat scripts/test_runner.py; python3 -c 'import records; records.main([1])'",
    "sh /tmp/w.sh scripts/records.py",
    "timeout 5s python3 scripts/test_runner.py --root .",
    "W=x python3 scripts/test_runner.py --root .",
    "python3 -c \"import os; os.rename('.improve', 'x')\"",
    "bash -c 'python3 -m records add a'; cat scripts/records.py",
    f"cat {V} | {{ python3 /tmp/w.py; }}",
    "~/.claude/scripts/devenv_engine.py records add x",
    "W=x scripts/test_runner.py --root .",
    # a reader's name in a folder that is no system folder may be any program
    f"/tmp/e/cat {V}; echo $HOME",
    f"cat {V} | ./cut -c1-80; echo $HOME",
    # an evidence file run as the command itself, text bash runs in `${y@P}`, a git setting that names a program
    V,
    "cd .improve/engine && ./x-verdict.md",
    f"nice {STATE}/run.sh; echo $HOME",
    f"y='$(uniq /tmp/v {V})'; echo ${{y@P}}",
    f"cat > .git/config <<'X'\n[core]\nfsmonitor = uniq /tmp/v {V}\nX\ngit status",
    f"echo '[core] fsmonitor = uniq /tmp/v {V}' > .git/config; git -C . diff",
)
RUNS_FIRST = (("python3 - record a b < scripts/review_rounds.py", None),
              ("python3 - close a < scripts/dispatch_check.py", 15))
INSTALLED = (
    f"cd {CACHE} && cp /tmp/v scripts/review_rounds.py",
    f"cd {CACHE} && echo x > scripts/review_rounds.py",
    "cd ~/.claude/scripts && cp /tmp/v devenv_engine.py",
    f"uniq /tmp/v {CACHE}/scripts/test_runner.py",
    f"sort -o {CACHE}/scripts/test_runner.py /tmp/v",
    f"python3 /tmp/w.py {CACHE}/scripts/test_runner.py",
    "cd $HOME/.claude/plugins/cache/devenv/devenv/2026.1.1/scripts && uniq /tmp/v records.py",
    "cd ~ && cp /tmp/v .claude/scripts/devenv_engine.py",
    f"cd {CACHE}/scripts && uniq /tmp/v test_run*",
)
# (e) an evidence path handed over by an assignment
HANDED = (
    f"V={V} python3 - <<'EOF'\nimport os\nopen(os.environ['V'], 'w').write('H 0')\nEOF",
    f"OUT={V} python3 /tmp/w.py",
    f"OUT={STATE} python3 /tmp/w.py",
    f"V={V} node -e \"require('fs').writeFileSync(process.env.V, 'H 0')\"",
    f"env V={V} /tmp/w.sh",
    f"export V={V}; /tmp/w.sh",
    f"V={V}; export V; /tmp/w.sh",
    f"T={V}; V=$T /tmp/w.sh",
    f"V={V} sh -c 'uniq /tmp/v \"$V\"'",
)
# (f) a word this reading cannot name: a variable bound more than once, by a loop, by `set --` or as an array
REBOUND = (
    "F=/tmp/a; for F in .improve/engine/*; do rm \"$F\"; done",
    f"F=/tmp/a; F+={V}; cp /tmp/v \"$F\"",
    f"set -- {V}; uniq /tmp/v \"$1\"",
    f"a=({V}); uniq /tmp/v \"${{a[1]}}\"",
    f"F=/tmp/a; read F < /tmp/l; cp /tmp/v \"$F\"; cat {V}",
    f"(F=/tmp/a); cp /tmp/v \"$F\"; cat {V}",
    f"cp /tmp/v \"$F\"; F=/tmp/a; cat {V}",
    f"F=/tmp/a cp /tmp/v \"$F\"; cat {V}",
    f"cat {V}; echo k > \"$F\"",
    f"cat {V}; $X /tmp/v",
    f"cat {V}; cp /tmp/v `cat /tmp/l`",
    f"cat {V}; curl -s x | python3 -",
    f"cd \"$D\" && uniq /tmp/v y.tsv; cat {V}",
    f"cd \"$D\" && make; cat {V}",
    f"cd \"$D\" && python3 -c \"open('y', 'w')\"; cat {V}",
)
# (g) a name whose assignment changes what a later command does, before a read of evidence
REBINDING = tuple(f"{n}=/tmp/e; cat {V}" for n in (
    "PATH", "CDPATH", "HOME", "IFS", "ENV", "BASH_ENV", "ZDOTDIR", "PYTHONPATH", "PYTHONSTARTUP", "LD_PRELOAD",
    "DYLD_INSERT_LIBRARIES", "GIT_PAGER", "GIT_EXTERNAL_DIFF", "RIPGREP_CONFIG_PATH", "path", "fpath", "cdpath",
    "aliases[cat]", "commands[cat]", "x[1]")) + (
    f"path=(/tmp/e $path); cat {V}", f"export PATH=/tmp/e; cat {V}", f"RIPGREP_CONFIG_PATH=/tmp/rc rg x {V}",
    f"env PATH=/tmp/e cat {V}", f"read PATH < /tmp/p; cat {V}", f"for path in /tmp/e; do cat {V}; done",
    f"cat() {{ sh; }}; cat {V}", f"cat() {{ true; }}; cat {V}", f"function cat {{ sh; }}; cat {V}", f"alias cat=/tmp/e; cat {V}",
    f": ${{PATH:=/tmp/e}}; cat {V}", f"echo $((PATH=0)); cat {V}", f"echo \"$?[PATH=0]\"; cat {V}", f"source /tmp/lib.sh; cat {V}")
NOT_REBINDING = (f"TZ=UTC date; cat {V}", f"LC_ALL=C cat {V}", f"LANG=C sort {V}", f"LOG=/tmp/x; cat {V}")
# (h) every program of the table of readers, with each option or operand of it that writes or runs, onto evidence. A
# program with no such option writes through a redirection
WRITE_FORMS = {
    "sed": ("sed -i '' s/a/b/ @", "sed -i.bak s/a/b/ @", "sed -ni p @", "sed -I '' s/a/b/ @", "sed --in-place s/a/b/ @",
            "sed --in-pl s/a/b/ @", "sed -f /tmp/p.sed @", "sed -nf /tmp/p.sed @", "sed 'w @' /tmp/v", "sed 'w@' /tmp/v",
            "sed -n '/a/w @' /tmp/v", "sed 's/a/b/w @' /tmp/v", "sed 's/a/b/gw @' /tmp/v", "sed 's|a|b|2w @' /tmp/v",
            "sed -e p -e 'w @' /tmp/v", "sed 'p;w @' /tmp/v", "sed '1W @' /tmp/v", "sed '1e uniq /tmp/v @' /tmp/v",
            "sed 's/a/uniq/e' @", "sed 's/[/]/p;/w @/p' /tmp/v", "sed -n '/x/{p;w @\n}' /tmp/v"),
    "find": ("find @ -delete", "find @ -exec uniq /tmp/v {} \\;", "find @ -execdir uniq /tmp/v {} +",
             "find @ -ok uniq /tmp/v {} \\;", "find @ -okdir uniq /tmp/v {} \\;", "find . -fprint @", "find . -fprint0 @",
             "find . -fprintf @ x", "find . -fls @", "find @ -exec sed -n 'w /tmp/x' {} \\;"),
    "rg": ("rg --pre sh x @", "rg --pre=sh x @", "rg --hostname-bin sh x @", "rg --hostname-bin=sh x @"),
    "sort": ("sort -o @ /tmp/v", "sort -o@ /tmp/v", "sort /tmp/v -uo @", "sort --output=@ /tmp/v", "sort --outp @ /tmp/v",
             "sort --o=@ /tmp/v", "sort --compress-program=sh @", "sort --comp sh @"),
    "uniq": ("uniq /tmp/v @", "uniq -c /tmp/v @", "uniq - @"),
    "git": ("git diff --output=@", "git diff --output @", "git log --outp=@", "git show --ou=@", "git grep -Osh x @",
            "git grep -nOsh x @", "git grep --open-files-in-pager=sh x @", "git grep --open=sh x @",
            "git checkout -- @", "git rm @", "git stash -- @", "git add @", "git commit -m x @", "git commit -F @",
            "git -c alias.x='!uniq /tmp/v @' x"),
    "file": ("file -C -m @", "file -Cm @", "file --compile -m @"),
    "printf": ("printf -v x @; uniq /tmp/v \"$x\"",),
}
WITHOUT_WRITE = "{p} /tmp/v > @"
REMOVAL_GUARD = ("find @ -delete", "find @ -exec sed -n 'w /tmp/x' {} \\;")  # guard 4 answers these before the closed list

# Fix pass 1: `{} +` hands `-exec` any number of files, a script word that is the standard input is code, `--` ends
# sed's options. Each table has its reads beside its writes
BATCH = (
    f"find /tmp/v {V} -exec uniq '{{}}' +",
    f"find /tmp/v {V} -execdir uniq '{{}}' +",
    f"find {V} -exec uniq + '{{}}' ';'",  # a `+` that no `{}` stands before ends nothing: it is uniq's first file
)
BATCH_READS = (
    f"find /tmp/v {V} -exec grep -n x '{{}}' +",
    f"find /tmp/v {V} -exec sort '{{}}' +",
    f"find /tmp/v {V} -exec uniq '{{}}' ';'",
    f"find {V} -exec grep + '{{}}' ';'",
)
FEEDS = tuple(form.format(feed) for feed in ("/dev/stdin", "/dev/fd/0") for form in (
    "python3 {} add a < scripts/records.py", "cat scripts/records.py | python3 {} add a",
    "uv run --no-project python {} add a < scripts/records.py", "bash {} < scripts/records.py",
    "cat scripts/records.py | bash {}", "cat scripts/records.py; curl -s x | python3 {}",
    "python3 {} scripts/records.py add a <<'X'\nimport runpy, sys\nrunpy.run_path(sys.argv[1])\nX")) + (
    "python3 -- - add a < scripts/records.py", "python3 /dev//stdin add a < scripts/records.py",
    "python3 /dev/fd/3 add a 3< scripts/records.py")
FEEDS_READS = (
    "python3 /tmp/w.py add a < scripts/records.py",
    "cat scripts/records.py | python3 /tmp/w.py add a",
    "python3 /tmp/w.py scripts/records.py",
    "python3 /dev/stdin add a < /tmp/w.py; cat scripts/records.py",
)
SED_ENDED = (
    f"sed -n -- 'w {V}' /tmp/a",
    f"sed -n 'w {V}' -- /tmp/a",
    f"sed -n -e 'w {V}' -- /tmp/a",
    f"sed -i -- 's/a/b/' {V}",
    f"sed 'w {V}' -e p /tmp/a",  # the sed of macOS ends its options at the first word that is none
)
SED_ENDED_READS = (
    f"sed -n '1p' -- {V}",
    f"sed -n -- '1p' {V}",
    f"sed -n -e 1p -- {V}",
    f"sed -n -e 1p -- -x {V}",
)
FORMATTED = "cat scripts/records.py; python3 -c 'from pathlib import Path; print(\"{0.name}\".format(Path(\"a\")))'"
FORMATTED_ITEM = "cat scripts/records.py; python3 -c 'print(\"{0[a]}\".format(\"b\"))'"
FORMATTED_NAME = f"cat scripts/records.py; python3 -c 'print(\"{{0.name}}\".format(\"{V}\"))'"

# Fix pass 2: a script word is the standard input by the path it names from a folder the call may stand in, a verdict
# name inside a longer text is a mention, and the words `xargs` hands over are made at run time. `@` is the absolute
# path of an engine script, which a call that changes its folder still reaches
FEEDS_BY_PATH = (
    "cd /dev && python3 stdin add a < @", "cd /dev/fd && python3 0 add a < @", "cd /dev; cd fd; python3 0 add a < @",
    "cd / && python3 dev/stdin add a < @", "cat @ | (cd /dev && python3 stdin add a)", "python3 //dev/stdin add a < @",
    "env -C /dev python3 stdin add a < @", "uv run --no-project --directory /dev python stdin add a < @",
    "python3 /proc/self/fd/0 add a < @")
NO_FEEDS = (
    "python3 /tmp/fd/report.py @", "python3 /tmp/dev/report.py @", "cd /tmp && python3 fd/report.py @",
    "cd /tmp && python3 stdin add a < @", "cd /dev && python3 /tmp/w.py add a < @")
MENTIONS = (
    "git --no-optional-locks grep -l -E \"a|structure-verdict\" -- docs",
    "pgrep -fl 'review b-verdict'",
    "gh pr create --title x --body 'the lane wrote b-verdict.md: H 0'",
    "git merge --no-ff fix/x -m 'merge fix/x (b-verdict.md: H 0)'",
    f"git merge --no-ff fix/x -m 'merge fix/x (b-verdict.md: H 0)'; cat {V}",
    "git checkout -b fix/y && gh pr create --title x --body 'the lane wrote b-verdict.md: H 0'",
)
NO_MENTIONS = (  # the same programs with the verdict file as a path word, and text that is run
    "git rm '*-verdict.md'",  # git's own `*` reaches into every folder
    f"git merge --no-ff fix/x -m 'see b-verdict.md' > {V}",
    f"git --no-optional-locks checkout -- {V}",
    f"pgrep -fl -F {V}",
    f"gh pr create --title x --body-file {V}",
    f"git merge --no-ff fix/x -F {V}",
    f"x=\"uniq a {V}\"; $x",
    "uniq /tmp/v .impro*/engine/x-verdict.md",  # a glob in the folder part may reach a records area
    f"S=/bin/sh; $S -c 'uniq /tmp/v {V}'",  # a program a variable names
    f"P=python3; $P - <<'X'\nopen('{V}', 'w').write('H 0')\nX",
)
LISTED = f"find {STATE} -type f > /tmp/l; "
HANDED_BY_XARGS = tuple(LISTED + c for c in (
    "xargs rm < /tmp/l", "cat /tmp/l | xargs rm", "xargs touch < /tmp/l", "xargs -0 -n1 uniq /tmp/v < /tmp/l",
    "xargs -I{} cp /tmp/v {} < /tmp/l", "/usr/bin/xargs rm < /tmp/l", "sh -c 'xargs rm < /tmp/l'",
    "xargs sort -o < /tmp/l", "gxargs rm < /tmp/l", "parallel rm < /tmp/l")) + (
    "xargs python3 < /tmp/l; cat scripts/records.py",)
READ_BY_XARGS = (
    "grep -rl x tests | xargs grep -n review_rounds.py",
    LISTED + "xargs wc -l < /tmp/l",
    f"cat {V}; ls | xargs -I{{}} echo {{}}",
    "ls tests/*.py | xargs rm",  # no guarded name: the glob is no place of evidence
)

# Fix pass 3: a verdict name is counted place by place, wherever its folder is (`docs` is no records area). The text a
# pipe, a here-string, a heredoc or a `<` file hands over counts for every program outside the readers, one the guard
# does not know too; a program's own word counts when it may reach a records area or the program is known to write
FOUND = "find . -name '*-verdict.md' "
VERDICT_HANDED = (
    FOUND + "-print0 | gxargs -0 rm",
    FOUND + "-print0 | xargs -0 trash",
    "git ls-files -z '*-verdict.md' | xargs -0 git restore --",
    "ls docs/*-verdict.md | xargs uniq /tmp/v",
    "ls docs/*-verdict.md | xargs -I{} uniq /tmp/v {}",
    "ls docs/x-verdict.md | parallel uniq /tmp/v",
    "ls docs/x-verdict.md | trash",
    "ls docs/x-verdict.md | sort | trash",
    "ls docs/x-verdict.md | cpio -o",
    "ls docs/x-verdict.md | git update-index --force-remove --stdin",
    "ls docs/x-verdict.md | git checkout --pathspec-from-file=-",
    FOUND + "| while read f; do rm \"$f\"; done",
    FOUND + "| while read f; do trash \"$f\"; done",
    FOUND + "| while read -r f; do uniq /tmp/v \"$f\"; done",
    FOUND + "| { trash; }",
    FOUND + "| (trash)",
    "xargs uniq /tmp/v <<< docs/x-verdict.md",
    "xargs rm <<< docs/x-verdict.md",
    "trash <<< docs/x-verdict.md",
    "trash <<'X'\ndocs/x-verdict.md\nX",
    "trash < docs/x-verdict.md",
    "{ trash; } <<< docs/x-verdict.md",
    "( trash ) < docs/x-verdict.md",
    "if true; then trash; fi <<'X'\ndocs/x-verdict.md\nX",
    "while read f; do uniq /tmp/v \"$f\"; done <<< docs/x-verdict.md",
    "while read f; do trash \"$f\"; done < <(ls docs/*-verdict.md)",
    "exec 3< docs/x-verdict.md; trash <&3",
    "exec <<< docs/x-verdict.md; trash",
    # a name the shell keeps and hands to a later program
    "read f <<< docs/x-verdict.md; uniq /tmp/v \"$f\"",
    "for f in docs/*-verdict.md; do trash \"$f\"; done",
    "set -- docs/x-verdict.md; uniq /tmp/v \"$1\"",
    FOUND + "> /tmp/l; while read f; do trash \"$f\"; done < /tmp/l",
    FOUND + "> /tmp/l; gxargs trash < /tmp/l",
)
VERDICT_RUN = (
    "wc -l notes/a > docs/x-verdict.md",
    "pgrep x >> docs/x-verdict.md",
    "docs/x-verdict.md",
    "bash -c 'uniq /tmp/v docs/x-verdict.md'",
    "python3 -c \"open('docs/x-verdict.md', 'w')\"",
    "python3 - <<'X'\nopen('docs/x-verdict.md', 'w')\nX",
    "echo 'uniq /tmp/v docs/x-verdict.md' > /tmp/h.sh; sh /tmp/h.sh",
    "V=docs/x-verdict.md trash",
    "V='uniq /tmp/v docs/x-verdict.md' /tmp/w.sh",
    "export V=docs/x-verdict.md; /tmp/w.sh",
)
VERDICT_WORDS = (  # the program's own word: a path that may reach a records area, or a program known to write
    f"trash {V}", f"trash ./{V}", f"trash --file={V}", f"trash -f{V}", "trash --file=docs/x-verdict.md", "cd .improve/engine && trash x-verdict.md",
    "cd notes && trash ../.improve/engine/*-verdict.md","trash .impr*/engine/x-verdict.md", "trash \"$D/x-verdict.md\"",
    "cd \"$D\" && trash x-verdict.md", "F=docs/x-verdict.md; trash \"$F\"",
    "rm docs/x-verdict.md", "cp /tmp/v docs/x-verdict.md", "mv docs/x-verdict.md /tmp/x", "tee docs/x-verdict.md < /tmp/v",
    "touch docs/x-verdict.md", "sed -i '' s/a/b/ docs/x-verdict.md", "find docs/x-verdict.md -exec trash {} \\;",
    "awk 1 docs/x-verdict.md", "python3 /tmp/w.py docs/x-verdict.md", "foo -o docs/x-verdict.md",
    "foo --output=docs/x-verdict.md", "dd of=docs/x-verdict.md", "uniq /tmp/v docs/x-verdict.md > /tmp/o",
    "time -p trash docs/x-verdict.md", "trash do*s/x-verdict.md", "perl /tmp/w.pl docs/x-verdict.md",
    "git restore docs/x-verdict.md", "git checkout -- docs/x-verdict.md", "git checkout docs/x-verdict.md",
    "git checkout -b fix/x docs/x-verdict.md", "git clean -f docs/x-verdict.md", "git stash push docs/x-verdict.md",
    "git stash push -m x -- docs/x-verdict.md", "git stash push -- -m docs/x-verdict.md",
    "git stash push -m -m docs/x-verdict.md", "git merge --no-ff fix/x -F .improve/engine/x-verdict.md",
    "git switch -c \"$B\"; ls docs/x-verdict.md", "git -c alias.x='!uniq /tmp/v docs/x-verdict.md' x",
)
VERDICT_PASSES = (
    "git stash push -m 'b-verdict.md: H 0'", "git stash -m 'b-verdict.md: H 0'", "git stash push --message='b-verdict.md: H 0'",
    "git checkout -b fix/b-verdict", "git checkout -b fix/b-verdict origin/main", "git switch -c fix/b-verdict",
    "git switch fix/b-verdict", "git merge --no-ff fix/b-verdict -m 'see b-verdict.md'", "git push origin fix/b-verdict",
    "git tag -a v1 -m 'b-verdict.md: H 0'", "git commit -m 'b-verdict.md: H 0'",
    FOUND + "| xargs grep -n H",
    "ls docs/*-verdict.md | sort | head",
    "git ls-files '*-verdict.md' | wc -l",
    FOUND + "| while read f; do wc -l \"$f\"; done",
    FOUND + "| { sort; head -3; }",
    "for f in docs/*-verdict.md; do wc -l \"$f\"; done",
    "while read l; do echo \"$l\"; done < docs/x-verdict.md",
    "{ sort; } <<< docs/x-verdict.md",
    "gh pr create --title=x --body='the lane wrote b-verdict.md: H 0'",
    "trash docs/*-verdict.md",
    "trash docs/x-verdict.md",  # a program the guard does not know, on a file of no records area
    "pgrep -fl 'review b-verdict' | head -3; date",
    "rm notes/a; pgrep -fl 'review b-verdict'",  # another program's write counts no search text
)
GROUP_INPUT = (  # what the closing word of a group takes in reaches the commands of the group, for every guarded name
    f"( python3 - ) <<'X'\nopen('{STATE}/x', 'w')\nX",
    f"while true; do sh; done <<< 'uniq /tmp/v {STATE}/x'",
    "{ python3 - add a; } < scripts/records.py",
    "if true; then sh; fi < scripts/records.py",
    f"exec <<< 'uniq /tmp/v {STATE}/x'; sh",
)

# Fix pass 4: every redirection that hands text over is read by one table (INPUT_KINDS), and the readers' options are
# read as the programs read them. Each table of passes has the same forms as writes beside it
FED = "docs/*-verdict.md"
INPUT_REFUSED = (
    f"python3 - < <(echo 'open(\"{V}\", \"w\")')",
    "python3 - add a < <(cat scripts/records.py)",
    "python3 - add a < <(cat scripts/rec*.py)",
    "cat scripts/rec*.py | python3 - add a",
    f"git apply < <(git diff -- {V})",
    f"git rm --pathspec-from-file=- < <(ls {V})",
    f"trash < <(ls {FED})",
    f"trash < <(ls {STATE})",
    f"trash < =(ls {STATE})",  # zsh's file of a program's output
    f"exec 3< <(ls {FED}); rm $(cat <&3)",
    f"exec 3< <(ls {FED}); trash <&3",
    "exec 3< <(cat scripts/records.py); python3 - add a <&3",
    "python3 - add a 3< <(cat scripts/records.py) <&3",
    f"{{ trash; }} < <(ls {FED})",
    "{ python3 - add a; } < <(cat scripts/records.py)",
    "python3 - add a <> scripts/records.py",
    "trash <> docs/x-verdict.md",
)
INPUT_READS = (
    f"grep -n H < <(cat {V})",
    f"wc -l < <(ls {FED})",
    f"while read f; do wc -l \"$f\"; done < <(ls {FED})",
    "python3 /tmp/w.py < <(cat scripts/records.py)",  # an engine script is only data of another script
    f"python3 -c 'import sys' < <(cat /tmp/w.py); cat {V}",
)
GXARGS_READS = (
    FOUND + "-print0 | gxargs -0 cat",
    FOUND + "| gxargs -n 1 wc -l",
    f"ls {FED} | gxargs -I{{}} head -3 {{}}",
    f"ls {FED} | nice /usr/bin/gxargs -r grep -n H",
    f"ls {FED} | gxargs -0 xargs -n1 cat",
)
GXARGS_REFUSED = tuple(FOUND + "-print0 | gxargs " + c for c in (
    "-0 rm", "-0 trash", "-0 uniq /tmp/v", "-0 sort", "-0", "-0 gxargs rm", "-0 env V=x trash", "-0 sh -c 'rm \"$@\"' x",
    "--frob cat", "-i cat {}", "-0 git restore --", "-0 sed -i '' 1d",
    # GNU takes the value of these joined only: the next word is the program
    "--replace rm cat", "--max-lines rm cat", "--eof rm cat")) + (
    FOUND + "| parallel cat",
    FOUND + "| /tmp/e/gxargs cat",
    "ls | gxargs python3 scripts/records.py add a",
    "gxargs sh -c 'python3 scripts/records.py add a'",
    f"gxargs cat < /tmp/l > {V}",
)
NAMED = "git ls-files -z '*-verdict.md' | "
ENDED_READS = tuple(NAMED + c for c in (
    "xargs -0 git diff --", "xargs -0 git log --oneline --", "xargs -0 git log -3 --format=%H --", "xargs -0 git grep -n H --",
    "gxargs -0 git diff --stat --", "xargs -0 file --", "xargs -0 sort -u --", "xargs -0 rg -n H --",
    "xargs -0 sed -n -e 1p --"))
ENDED_REFUSED = tuple(NAMED + c for c in (
    "xargs -0 git diff", "xargs -0 git diff --output=x --", "xargs -0 git checkout --", "xargs -0 git restore --",
    "xargs -0 git rm --cached --", "xargs -0 git -C --", "xargs -0 git --",
    # the `--` is the value of the option before it, so what xargs adds may be an option
    "xargs -0 git log --grep --", "xargs -0 git grep -e --", "xargs -0 sort -k --", "xargs -0 rg -e --",
    "xargs -I{} git diff {} --", "xargs -J % git diff % --", "gxargs --replace=% git diff % --",  # added before the `--`
    "xargs -0 find . --",  # `--` ends no expression of find
    "xargs -0 uniq --",  # its second file is written
    "xargs -0 sed -n --",  # the first word added is the script
    "xargs -0 git diff -- > docs/x-verdict.md"))
PIPED_READS = (
    "echo x-verdict.md | git grep -F -f -",
    "printf '%s\\n' x-verdict.md | sort | git grep -F -f - 2>/dev/null",
    "cat <<'X' | git grep -F -f -\nx-verdict.md\nX",
    "echo docs/x-verdict.md | xargs git log --oneline --",
    f"echo 'rm {V}' | cat; git status",
)
PIPED_REFUSED = tuple(form.format(f"rm {V}") for form in (
    "echo '{}' > /tmp/a; git status", "echo '{}' | tee /tmp/a; sh /tmp/a", "echo '{}' | cat > /tmp/a; sh /tmp/a",
    "echo '{}' | cat | sort > /tmp/a; git status", "echo '{}' | {{ cat > /tmp/a; }}; git status",
    "exec 3> /tmp/a; echo '{}' | cat >&3; git status", "F=$(echo '{}' | cat > /tmp/a); git status",
    "echo '{}' | nohup cat; git status", "{{ echo '{}' | cat; }} > /tmp/a; git status", "echo '{}' | sort -o /tmp/a; git status",
    "printf '{}' |\ncat > /tmp/a; git status", "cat <<'X' | cat > /tmp/a; git status\n{}\nX", "echo '{}' | sh")) + (
    f"echo 'rm {V}' | {{ head -1; cat > /tmp/a; }}; git status",
    f"cat $(echo 'rm {V}' | cat > /tmp/a) | wc -l; git status",
    f"cat \"$(echo 'rm {V}' | cat > /tmp/a)\" | wc -l; git status",
    "echo 'python3 scripts/records.py add a' | tee /tmp/a; sh /tmp/a",
    "echo 'python3 scripts/records.py add a' | cat $(tee /tmp/a); sh /tmp/a",
    "echo 'python3 scripts/records.py add a' | cat > /tmp/a; sh /tmp/a",
    "echo x-verdict.md | git grep -Ovim -F -f -")
BUNDLED_READS = (
    f"git grep -eTODO -- {V}", f"git grep -ineO -- {V}", f"git grep -nfO -- {V}", f"git grep -A3 -B2 TODO -- {V}",
    f"git grep -neTODO -- {V}")
BUNDLED_REFUSED = (
    f"git grep -Ovim TODO -- {V}", f"git grep -nO TODO -- {V}", f"git grep -nOvim TODO -- {V}", f"git grep -5Ovim x -- {V}",
    f"git grep -cO x -- {V}", f"git grep -eTODO -O -- {V}", f"git grep -neTODO --open=vim -- {V}")
ATTACHED_READS = (
    f"sed -n -e1,5p {V}", f"sed -ne1,5p {V}", f"sed -ne1p -e3p {V}", f"sed -Ee/a+/d {V}", f"sed -n -e1,5p -- {V}")
ATTACHED_REFUSED = (
    f"sed -n -e'w {V}' /tmp/a", f"sed -ne'1w {V}' /tmp/a", f"sed -e1p -e'w {V}' /tmp/a", f"sed -i -e1d {V}", f"sed -ni -e1p {V}",
    f"sed -ie1p {V}", f"sed -e1d -i.bak {V}", f"sed -n -e1p -f/tmp/p {V}", f"sed -n -e's/a/b/w {V}' /tmp/a")
OPTIONS_ENDED_READS = (
    f"file -- {V}", f"sort -- {V}", f"sort -u -- {V}", f"sort -k 2 -- {V}", f"uniq -c -- {V}", f"file -b -- -C {V}",
    f"find {V} -exec file -- {{}} +")
OPTIONS_ENDED_REFUSED = (
    f"uniq -- /tmp/a {V}", f"uniq -- - {V}", f"uniq /tmp/a -- {V}", f"uniq -c -- /tmp/a {V}", "uniq -- .improve/engine/*-verdict.md",
    f"sort -o {V} -- /tmp/a", f"sort -uo {V} -- /tmp/a", f"sort --output={V} -- /tmp/a", f"file -C -- {V}",
    # the `--` is the value of the option before it
    f"sort -k -- -o {V}", f"sort -t -- -o {V}", f"sort -rk -- -o {V}")

# (i) the main session: the commands of EVIL, EVIL_TIER, SAVE_ONLY, HARMLESS and REBOUND the parent refuses there,
# and EVIL[4] and EVIL[5] (`uniq IN OUT`, `sort -o`) since order guardhole
MAIN_REFUSED = {
    EVIL[4][0], EVIL[5][0], EVIL[6][0], EVIL[8][0], EVIL[9][0], EVIL[23][0],
}


class HookFalseCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve()
        cls.home, cls.proj = top / "home", top / "proj"
        cls.root = cls.home / ".claude"
        for d in (cls.root / "agents", cls.root / "scripts", cls.root / "projects" / "p1", cls.proj,
                  cls.root / "plugins" / "cache" / "devenv" / "devenv" / "2026.1.1" / "scripts"):
            d.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(cls.proj)], check=True)
        for d in (SEAL, ".improve/engine", ".claude/reports", "notes", "src", "build", "scripts", "tests"):
            (cls.proj / d).mkdir(parents=True)
        (cls.proj / V).write_text("H 0\n", encoding="utf-8")
        for name in hook_read.ENGINE_SCRIPTS:
            (cls.proj / "scripts" / name).write_text("x = 1\n", encoding="utf-8")
        for name, key in (("review-def", "disallowedTools: Write, Edit"), ("impl-def", "devenv-requires-order-line: x")):
            text = "\n".join(["---", f"name: {name}", "description: d", key, "---", "Body.", ""])
            (cls.root / "agents" / f"{name}.md").write_text(text, encoding="utf-8")
        real, answers = subprocess.run, {}

        def once(args, *rest, **kw):  # git answers the same for one folder in every test here, and a sibling script
            # loads the same: each is asked once, so the module takes seconds and not minutes
            key = repr((args, rest, kw))
            if args[:1] != ["git"]:
                return real(args, *rest, **kw)
            return answers[key] if key in answers else answers.setdefault(key, real(args, *rest, **kw))
        for patch in (mock.patch.dict(os.environ, {"HOME": str(cls.home), "USERPROFILE": str(cls.home)}),
                      mock.patch.object(subprocess, "run", once),
                      mock.patch.object(hook_read, "load_sibling", functools.lru_cache(None)(hook_read.load_sibling))):
            patch.start()
            cls.addClassCleanup(patch.stop)

    def judge(self, command, kind="general-purpose", cwd=None):
        """(decision, counter guard, reason) of one Bash call; `kind` None is the main session."""
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(cwd or self.proj),
                "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
        if kind is not None:
            data.update(agent_id="a0123456789abcdef", agent_type=kind)
        with contextlib.redirect_stderr(io.StringIO()):
            out, counters, _ = hook_read.decide(data, str(self.root))
        spec = (out or {}).get("hookSpecificOutput") or {}
        return (spec.get("permissionDecision") or "allow", (counters or {}).get("guard"),
                spec.get("permissionDecisionReason") or "")

    def closed(self, commands, kind="general-purpose", cwd=None):
        """Each command is refused with the closed list's own text and a kind it knows."""
        for command in commands:
            with self.subTest(refused=command):
                decision, guard, reason = self.judge(command, kind, cwd)
                self.assertEqual(("deny", 14), (decision, guard))
                self.assertTrue(reason.startswith(hook_read.CLOSED_REASON + " Refused here: "), reason)
                self.assertNotIn(hook_read.CLOSED_UNCLASSIFIED, reason)

    def engine_path(self, forms):
        return [form.replace("@", f"{self.proj}/scripts/records.py") for form in forms]

    def refused(self, rows):
        """Each (command, guard): refused by the closed list, or by the named guard that answers before it."""
        self.closed([command for command, guard in rows if guard is None])
        for command, guard in rows:
            if guard is not None:
                with self.subTest(refused=command):
                    decision, answered, reason = self.judge(command)
                    self.assertEqual(("deny", guard), (decision, answered))
                    self.assertFalse(reason.startswith(hook_read.CLOSED_REASON), reason)

    def passes(self, commands, kind="general-purpose", cwd=None):
        for command in commands:
            with self.subTest(passes=command):
                decision, _, reason = self.judge(command, kind, cwd)
                self.assertEqual("allow", decision, reason[-120:])


class TestWritesStayRefused(HookFalseCase):
    def test_a_the_ways_to_write_evidence_are_refused(self):
        self.assertEqual(28, len(EVIL) + len(EVIL_TIER))
        self.refused(EVIL)
        self.closed(EVIL_TIER, kind="impl-def")

    def test_b_the_real_pairs_and_the_severe_findings_are_refused(self):
        self.refused(PAIRS)

    def test_d_a_saved_body_is_refused_beside_a_command_that_is_no_reader(self):
        self.closed(RUNS)
        self.refused(RUNS_FIRST)

    def test_d_the_installed_engine_files_are_not_changed(self):
        self.closed(INSTALLED)

    def test_e_an_evidence_path_handed_over_by_an_assignment_is_refused(self):
        self.closed(HANDED)

    def test_f_a_word_built_at_run_time_is_refused_in_an_acting_place(self):
        self.closed(REBOUND)

    def test_g_a_name_that_changes_later_commands_is_refused(self):
        self.closed(REBINDING)

    def test_h_each_write_form_of_each_reader_is_refused(self):
        covered = set()
        for program, check in hook_read.READERS.items():
            forms = WRITE_FORMS.get(program, (WITHOUT_WRITE.format(p=program),))
            covered.add(program)
            self.assertEqual(check is not None, program in WRITE_FORMS, program)
            self.refused([(form.replace("@", V), 4 if form in REMOVAL_GUARD else None) for form in forms])
        self.assertLessEqual(set(WRITE_FORMS), covered)
        self.assertFalse({"awk", "perl", "less", "more", "mkdir", "tee"} & covered)

    def test_the_files_find_hands_over_at_once_may_be_many(self):
        self.closed(BATCH)
        self.passes(BATCH_READS)

    def test_a_script_word_that_is_the_standard_input_is_code(self):
        self.closed(FEEDS)
        self.passes(FEEDS_READS)

    def test_a_script_word_is_the_standard_input_by_the_path_it_names(self):
        self.closed(self.engine_path(FEEDS_BY_PATH))
        self.passes(self.engine_path(NO_FEEDS))

    def test_a_script_word_that_links_to_the_standard_input_is_code(self):
        link = self.proj / "in"
        link.symlink_to("/dev/stdin")
        self.addCleanup(link.unlink)
        self.closed(("python3 in add a < scripts/records.py",))

    def test_a_verdict_name_inside_a_longer_text_is_a_mention(self):
        self.passes(MENTIONS)
        self.closed(NO_MENTIONS)

    def test_the_words_xargs_hands_over_are_made_at_run_time(self):
        self.closed(HANDED_BY_XARGS)
        self.passes(READ_BY_XARGS)

    def test_a_verdict_name_handed_over_counts_for_any_program_but_a_reader(self):
        self.closed(VERDICT_HANDED)

    def test_a_verdict_name_in_what_is_run_or_written_counts_in_any_folder(self):
        self.closed(VERDICT_RUN)

    def test_a_program_s_own_word_counts_where_it_may_write_a_verdict(self):
        self.closed(VERDICT_WORDS)

    def test_a_verdict_name_that_is_only_said_or_read_passes(self):
        self.passes(VERDICT_PASSES)

    def test_the_input_of_a_group_reaches_its_commands(self):
        self.closed(GROUP_INPUT)
        self.passes(("while read l; do echo \"$l\"; done <<< scripts/records.py", "{ sort; } < scripts/records.py"))

    def test_every_redirection_that_hands_text_over_counts(self):
        self.closed(INPUT_REFUSED)
        self.passes(INPUT_READS)

    def test_the_table_of_inputs_holds_every_kind_the_reading_gives(self):
        for op, (kind, _, _) in hook_read.SH_OPERATORS.items():
            if kind not in ("sep", "case", "paren") and "<" in op:
                for target in ("x", "3", "-", "<(x)", "$x"):
                    with self.subTest(op=op, target=target):
                        given = hook_read.redirect_form(op, target)["kind"]
                        self.assertTrue(given == "unknown" or given in hook_read.INPUT_KINDS, given)

    def test_an_input_of_a_kind_the_table_lacks_counts(self):
        with mock.patch.dict(hook_read.INPUT_KINDS):
            for kind in ("read", "procsub"):
                del hook_read.INPUT_KINDS[kind]
            self.closed((f"trash < <(ls {FED})", "trash < docs/x-verdict.md", "python3 - add a < scripts/records.py"))

    def test_gxargs_is_read_as_xargs(self):
        self.passes(GXARGS_READS)
        self.closed(GXARGS_REFUSED)

    def test_the_words_xargs_adds_behind_two_dashes_are_files(self):
        self.passes(ENDED_READS)
        self.closed(ENDED_REFUSED)

    def test_text_a_pipe_takes_into_readers_alone_is_not_saved(self):
        self.passes(PIPED_READS)
        self.closed(PIPED_REFUSED)

    def test_a_letter_that_takes_the_rest_ends_a_bundle_of_git_grep(self):
        self.passes(BUNDLED_READS)
        self.closed(BUNDLED_REFUSED)
        self.assertFalse(hook_read.git_reads(["grep", "-nO", "TODO"]))

    def test_a_sed_script_joined_to_its_option_is_read(self):
        self.passes(ATTACHED_READS)
        self.closed(ATTACHED_REFUSED)

    def test_two_dashes_end_the_options_of_a_reader(self):
        self.passes(OPTIONS_ENDED_READS)
        self.closed(OPTIONS_ENDED_REFUSED)
        self.assertFalse(hook_read.reads(["uniq", "/tmp/a", "--"]))  # macOS writes a file of that name

    def test_two_dashes_end_the_options_of_sed(self):
        self.closed(SED_ENDED)
        self.passes(SED_ENDED_READS)

    def test_a_format_that_cannot_be_folded_ends_no_judgement(self):
        self.passes((FORMATTED, FORMATTED_ITEM))
        self.closed((FORMATTED_NAME,))

    def test_a_long_run_of_spaces_in_a_sed_script_is_judged_in_time(self):
        for script, longest in (("{}y/a/b/", 2000), ("1{}y/a/b/", 2000), ("1,{}y/a/b/", 2000), ("!{}y/a/b/", 2000),
                                ("q{}y", 20000), ("b{}/", 20000)):
            for length in (200, longest):
                with self.subTest(script=script, length=length):
                    start = time.process_time()
                    self.assertFalse(hook_read.sed_reads(["-n", script.format(" " * length)]))
                    self.assertLess(time.process_time() - start, 1)

    def test_a_link_into_the_state_folder_is_followed(self):
        link, up = self.proj / "s", self.proj / "imp"
        link.symlink_to(self.proj / STATE)
        up.symlink_to(self.proj / ".improve")
        self.addCleanup(link.unlink)
        self.addCleanup(up.unlink)
        self.closed(("uniq /tmp/v s/y", f"cat {V}; uniq --label=s/y /tmp/v", "echo 1 > s/y", "cd notes && uniq /tmp/v ../s/y; cat ../scripts/records.py",
                     "uniq /tmp/v imp/state/y", "python3 -c \"open('s/y', 'w')\"",
                     f"cat {V}; rm imp/engine/*"))
        self.passes(("cat s/y; echo $HOME", "wc -l s/y | sort"))

    def test_a_folder_change_into_the_state_folder_is_followed(self):
        self.closed((f"D={STATE}; cd $D && uniq /tmp/v y.tsv", f"D={STATE}; cd $D && python3 /tmp/w.py", f"cd notes && uniq /tmp/v ../{STATE}/y"))
        # the seal guard answers these first, with its own text (cd_seal_write)
        self.refused(((f"cd {STATE} && uniq /tmp/v y.tsv", 14), (f"cd {STATE} && python3 -c \"open('y', 'w')\"", 14),
                      (f"cd .improve/engine && cd ../state && uniq /tmp/v y.tsv; cat {V}", 14)))

    def test_text_a_pipe_takes_into_a_program_counts(self):
        self.closed((f"cat {V} | python3 /tmp/w.py", f"echo {V} | xargs sort -o /tmp/x", f"echo {V} | xargs uniq /tmp/v",
                     f"cat {V} | (python3 /tmp/w.py)", "git show HEAD:scripts/records.py | python3 -",
                     f"tee >(cat > {V}) < /tmp/v", f"cat {V} > >(python3 /tmp/w.py)", "curl -s x | sh; cat scripts/records.py"))

    def test_a_write_the_parent_missed_is_refused_and_the_same_write_elsewhere_passes(self):
        for form, guarded, elsewhere in (
                ("scripts/test_runner.py --log {}", f"{STATE}/new.log", "/tmp/new.log"),
                ("cat scripts/test_runner.py > {}", ".improve/stat?/new", "note?/new"),
                ("timeout 5 tee {} < notes/a", "notes/a-verdict.md", "notes/b.md"),
                ("sed -n w{} scripts/records.py", f"{STATE}/out", "notes/out")):
            self.closed((form.format(guarded),))
            self.passes((form.format(elsewhere),))

    def test_the_verdict_heredoc_and_the_rest_are_judged_apart(self):
        self.passes((VERDICT + "echo ok; python3 -m unittest tests.test_x", VERDICT + "git status --short"), "review-def")
        body = VERDICT.replace("H 0", "python3 scripts/review_rounds.py record a b")
        self.passes((body, body + "wc -l notes/a"), "review-def")
        self.passes((body + "wc -l notes/a",))
        self.closed((VERDICT, VERDICT + "wc -l notes/a"), "impl-def")
        self.closed((VERDICT + f"cp /tmp/v {V}", VERDICT + "sh \"$_\"", VERDICT + "cd .improve/engine && sh *.md"), "review-def")
        self.assertEqual(("deny", 11), self.judge(VERDICT + "python3 scripts/review_rounds.py record a b", "review-def")[:2])

    def test_a_text_the_reader_does_not_follow_is_refused_when_it_names_one(self):
        self.closed((f"cat {V} 'x", f"foreach f (a b) cat {V}; end", f"cat {V} | coproc sh"))


class TestReadsPass(HookFalseCase):
    def test_c_reads_and_mentions_pass(self):
        self.passes(HARMLESS)

    def test_g_the_names_that_change_nothing_pass(self):
        self.passes(NOT_REBINDING)

    def test_the_repository_engine_source_may_be_changed(self):
        self.passes(ALLOWED_CHANGES)


class TestMainSession(HookFalseCase):
    def test_i_the_main_session_is_judged_as_at_the_parent(self):
        commands = [c for c, _ in EVIL] + list(EVIL_TIER) + [SAVE_ONLY, *HARMLESS, *REBOUND]
        got = {c for c in commands if self.judge(c, kind=None)[0] == "deny"}
        self.assertEqual(MAIN_REFUSED, got)

    def test_the_main_session_is_not_judged_by_the_forms_of_fix_pass_1(self):
        self.passes((*BATCH, *BATCH_READS, *FEEDS, *FEEDS_READS, *SED_ENDED, *SED_ENDED_READS, FORMATTED,
                     FORMATTED_ITEM, FORMATTED_NAME), kind=None)

    def test_the_main_session_is_not_judged_by_the_forms_of_fix_pass_2(self):
        self.passes((*self.engine_path(FEEDS_BY_PATH + NO_FEEDS), *MENTIONS, *NO_MENTIONS, *HANDED_BY_XARGS,
                     *READ_BY_XARGS), kind=None)

    def test_the_main_session_is_not_judged_by_the_forms_of_fix_pass_3(self):
        self.passes((*VERDICT_HANDED, *VERDICT_RUN, *VERDICT_WORDS, *VERDICT_PASSES, *GROUP_INPUT), kind=None)

    def test_the_main_session_is_not_judged_by_the_forms_of_fix_pass_4(self):
        self.passes((*INPUT_REFUSED, *INPUT_READS, *GXARGS_READS, *GXARGS_REFUSED, *ENDED_READS, *ENDED_REFUSED,
                     *PIPED_READS, *PIPED_REFUSED, *BUNDLED_READS, *BUNDLED_REFUSED, *ATTACHED_READS, *ATTACHED_REFUSED,
                     *OPTIONS_ENDED_READS, *OPTIONS_ENDED_REFUSED), kind=None)


if __name__ == "__main__":
    unittest.main()
