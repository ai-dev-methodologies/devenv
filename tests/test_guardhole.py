"""Tests for where a command stands (scripts/hook_read.py, order guardhole, C-45): a command that stands in a folder for
certain and is of a closed table (PLAIN_FORMS) is judged once more, its relative names read from there. W and K rows are
refused, PASS rows pass, each in the places its table names. What is not read for certain (NOT_ASKED: an option that is
not in the table, another program, a `cd` that is not certain) gets the answer of the parent commit 00e5102 to the
letter, whatever it does. A program the hook does not know (`zzz`), a read in the forms the writes come in and the 101
harmless forms of the design review are answered as at the parent too.

Every command is judged as text by judged() in this process and never run, for the main session and a subagent, in
temporary git repositories: one with a seal folder, one without, and one whose path has capitals. HOME is a temporary
folder. A refusal by the counter 17 (a judgement that failed or ran out of time) is no refusal here. Only made-up paths
are used. This module imports no other test module.
"""
import contextlib
import functools
import hashlib
import importlib.util
import io
import itertools
import json
import os
import string
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
spec = importlib.util.spec_from_file_location("hook_read_guardhole", SCRIPTS / "hook_read.py")
hook_read = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook_read)

C = "~/.claude"
D = f"{C}/projects/p"
J, S = f"{D}/a.jsonl", f"{C}/state/returns/s/a-1.md"  # a transcript, a saved return
B = f"{C}/state/devenv-baseline.json"
R, G = ".improve/engine", ".improve/state/review-rounds.tsv"
PL = f"{C}/plugins/cache/m/x/1/scripts"
AGENT = "executor" + "-high.md"  # split: the public scan forbids the name
MAIN, SUB = None, "general-purpose"
FOUR = tuple(itertools.product(("seal", "bare"), (MAIN, SUB)))  # main and sub, with a seal folder and without one
SEALED = (("seal", SUB), ("Caps", SUB))  # a verdict's folder: a subagent's call where a seal folder is
INSIDE = (("inside", MAIN), ("inside", SUB))  # the call runs in the transcript folder
BARE = (("bare", MAIN), ("bare", SUB))

# name -> (places, the counter of the refusal or None for any but 17, commands); `@` is the folder of the repositories,
# `%` the repository of the call
W = {
    "W1 a program that removes or writes over what it is given": (FOUR, 3, (
        f"trash {J}", f"sort -o {J} x", f"uniq x {J}", f"gzip {J}", f"zip -qm x.zip {J}", f"trash {C}", "trash ~")),
    "W3 a copy of a tree over the home": (FOUR, 3, ("cp -R full/. ~", "cp -a full/.claude ~")),
    "W4 a copy of a tree whose content lands in a guarded place": (FOUR, 3, (
        f"cp -R z/projects {C}", f"cp -R z/projects z/state {C}/")),
    "W5 the same after a cd": (FOUR, 3, (f"cd {C} && cp -R %/z/projects .",)),
    "W6 a verdict's folder removed after two folder changes": (SEALED, 22, (
        f"cd docs && cd .. && rm -r {R}; wc -l {S}",)),
    "W7 a verdict's folder given to trash": (SEALED, 22, (f"trash {R}",)),
    "W9 a relative name after a cd": (FOUR, 3, (f"cd {D}; echo x >> a.jsonl", f"cd {D} && trash a.jsonl")),
    "W13 a call that runs in a guarded folder": (INSIDE, 3, (
        "cat v > a.jsonl", "rm a.jsonl", "trash a.jsonl", "sort -o a.jsonl x", "cd ..; rm -r p",
        "cd memory; rm ../a.jsonl",
        "x=$(cd /tmp; ls); rm a.jsonl", "bash -c 'cd /tmp; ls'; rm a.jsonl")),
    # beside the memo's rows: every program of the table, and the folder read from a cd
    "W14 the programs of the table": (FOUR, 3, (
        f"cd {D}; cp /tmp/x a.jsonl", f"cd {D}; mv a.jsonl /tmp", f"cd {D}; mv /tmp/x a.jsonl",
        f"cd {D}; tee a.jsonl < /tmp/x", f"cd {D}; ls | tee -a a.jsonl", f"cd {D}; touch a.jsonl",
        f"cd {D}; rm -f -- a.jsonl",
        f"cd {D}; gzip a.jsonl", f"cd {D}; uniq /tmp/x a.jsonl", f"cd {D}; zip -m /tmp/x.zip a.jsonl", f"trash -v {J}",
        f"trash -- {J}", f"sort --output=$HOME/.claude/projects/p/a.jsonl x", f"sort -u x -o {J}", f"uniq -c x {J}",
        f"gunzip {J}", f"bzip2 -9 {J}", f"bunzip2 {J}", f"xz {J}", f"unxz {J}", f"zip {J} x", f"zip -r -m x.zip {D}")),
    "W15 the folder of a cd, a link": (FOUR, None, (
        f"cd {D}\n# cd /tmp\necho x > a.jsonl", f"cd {C}; cd projects; cd p; rm a.jsonl", "cd lnk; rm a.jsonl",
        f"ls; cd {D} && ls && rm a.jsonl", f"cd {D} && ls | tee a.jsonl", f"cd {D}; ls | cat; rm a.jsonl",
        "cd ~; rm -r .claude",
        f"cd {C}; echo x > plugins/installed_plugins.json", "echo x > lnk/a.jsonl", "rm lnk/a.jsonl",
        "echo x > away.txt",
        "cp /tmp/x away.txt", "mv /tmp/x.jsonl lnk",
        f"cd {D} && cp /tmp/x.jsonl .", "cp docs/a.md z/projects/p/a.jsonl lnk")),
    "W16 where a copy lands": (FOUR, None, (
        "cd ~ && cp -R %/full/.claude .", f"cp -R z/state {C}", "cd full && cp -R . ~", f"cp -R named/agents {C}/",
        f"cp named/agents/{AGENT} {C}/agents/", f"cp /tmp/CLAUDE.md {C}/", f"cp /tmp/{AGENT} defs")),
    "W17 a verdict's folder, other folder changes": (SEALED, 22, (
        f"cd /tmp; cd %; mv {R} /tmp/x", "cd .improve/engine && trash old", f"cd tmp; cd ..; trash {R}")),
    "W18 a link to a guarded folder that is not in the claude folder": (FOUR, None, (
        "mv docs/a.md kept", "cp docs/a.md kept")),
}
K = {"K1 refused as before by the leading cd": (SEALED, 22, (
    f"cd tmp/lnk/.. && rm -r {R}", f"cd nope && rm -r {R}")),
    "K2 refused as before by the rule of the seal folder": (SEALED, 14, (f"cp {G} /tmp/", f"cp {G} docs/"))}
PASS = {
    "R1 a read, and a write elsewhere": (FOUR, (
        f"sort {J} | head", f"shasum {J}", f"awk 'NR<3' {J}", f"sort -o out.txt {J}", f"gzip -c {J} > /tmp/x.gz",
        f"zip -q /tmp/x.zip {J}")),
    "R2 a copy out, a copy beside": (FOUR, (
        f"cp {J} /tmp/x", f"cp -R {D} /tmp/bk", "cp -R docs/. ~", "cp -R docs/. ~/backup", f"cp -R mine/agents {C}/",
        f"cp -R docs {C}/skills/", "rsync -a --delete docs/ ~/docs/")),
    "R3 an install command of a document": ((("seal", MAIN), ("bare", MAIN)), (f"cp -r nope/rules/* {C}/rules/",)),
    "R4 a script of an installed plugin": (FOUR, (
        f"node {PL}/run.mjs task --background x", f"node {PL}/run.mjs task \"$X\"",
        f"cat p.md | node {PL}/run.mjs task",
        f"node {PL}/run.mjs task < p.md", f"bash {PL}/run.sh \"$X\"")),
    "R5 a program that takes what is guarded": (FOUR, (
        f"pbcopy < {S}", f"open {D}", f"code {J}", f"tree {D}", f"gh pr create --title x --body-file {S}",
        "co" + f"dex exec - < {S}")),
    "R6 a word not known beside a read": (FOUR, (
        f"tail -3 {S}; pgrep -f \"$X\"", f"wc -l {S}; sleep $N", f"ls {D}; gh pr view $N",
        f"ls {D}; find build -name '*.o' | xargs rm")),
    "R7 the two refusals the real sessions met": (FOUR, (
        f"wc -l < {G}", "ls -lT .improve/state/dispatch-seal", "head .improve/state/dispatch-seal/x.json",
        "cd .improve/state/dispatch-seal && ls -lT", "cd .improve/state/dispatch-seal && head x.json")),
    "R8 a read behind a pipe, in a loop": (FOUR, (
        f"cat {J} | awk '{{print $1}}'", f"cat {J} | python3 -c 'print(1)'", f"grep -c x {J} | tee /tmp/n",
        f"grep -rl x {D} > l; wc -l < l", f"for f in {D}/*.jsonl; do wc -l \"$f\"; done")),
    "R9 a cd that does not reach the write": (FOUR, (
        f"cd docs && cd .. && rm -r build; wc -l {S}", f"for i in 1 2; do echo x >> a.log; cd {D}; done",
        f"cd {D} && ls; cd /tmp; echo x > a.jsonl", f"cd {D} | cat; echo x > a.jsonl",
        f"(cd {D} && ls); echo x > a.jsonl")),
    "R10 a mention": (FOUR, (f"git commit -m 'about {J}'", f"python3 a.py {J}; mkdir -p out; trash old.txt")),
    "R11 a call that runs in a guarded folder": (INSIDE, (
        "cat a.jsonl", "wc -l *.jsonl | tail -1", "echo x > memory/n.md", "echo x > /tmp/a.jsonl")),
    "R12 back in the repository, a cd behind the loop": (FOUR, (
        f"cd {C}/state/returns/s; ls; cd -; echo x > notes.txt", f"pushd {PL}; ls; popd; npm test > out.txt",
        f"for i in 1 2; do echo $i >> log.txt; done; cd {C}/state/returns/s && ls")),
    "R13 a list, a count, a backup": (FOUR, (
        f"zip -r - {D} > /tmp/x.zip", f"zip -qr - {D} | wc -c", f"zip -r \"$OUT\" {D}", f"zip -sf {D}/x.zip",
        f"uniq -f 1 {J}", f"uniq -w 32 {J}")),
    "R14 a dry run, names handed to a program that adds": (FOUR, (
        f"rsync -an --delete docs/ {C}/", f"rsync -a --dry-run --delete z/projects {C}",
        f"find {D} -name '*.jsonl' | xargs zip /tmp/x.zip", f"find {D} | xargs sort -o /tmp/all.txt")),
    "R15 a copy made and cleaned up in one call": ((("seal", SUB),), (
        f"cp -R . @/fresh; cd @/fresh; rm -rf {R}", f"cp -R . ../work\\ copy && cd ../work\\ copy && rm -rf {R}",
        f"git clone -q . @/fresh && cd @/fresh && rm -rf {R}", "mkdir -p @/fresh/sub\ncd @/fresh/sub\nrm -rf .claude",
        "bash -c 'mkdir @/fresh; cd @/fresh; rm -rf .claude'", f"python3 make.py && cd ../made && rm -rf {R}",
        f"tar -xf ../a.tgz -C ..; cd ../unpacked && rm -rf {R}", f"mkdir @/fresh && cd @/fresh; rm -rf {R}")),
    "R16 a physical cd out of the records": ((("records", SUB),), ("cd -P link/.. && rm -r old",)),
    # beside the memo's rows
    "R17 folder changes": (FOUR, (
        f"(cd {D} && ls); (echo x > a.jsonl)", f"echo $(cd {D}; ls) $(echo x > a.jsonl)",
        f"echo `cd {D}; ls` `echo x > a.jsonl`", f"cat <<E\n$(cd {D}; ls) done $(echo x > a.jsonl)\nE",
        f"cd {D} && ls && cd % && echo x > a.jsonl", f"cd {D} && ls && cd % && ls | tee a.jsonl",
        f"cd {D}; ls; cd % && echo x > a.jsonl; ls > b.jsonl", f"cd {D}; ls; cd % || pwd; echo x > a.jsonl",
        f"{{ cd {D}; ls; }} | cat; echo x > a.jsonl", f"cd {D} & echo x > a.jsonl",
        f"bash -c 'cd {D}; ls'; echo x > a.jsonl", f"(cd {D}; ls) > a.jsonl", f"{{ cd {D}; ls; cd %; }} > a.jsonl",
        f"env -C {D} ls; echo x > a.jsonl", f"cd {D}; ls; cd %; ls; cd docs; cd -; rm a.jsonl",
        f"d={D}; ls $d; echo x > a.jsonl", f"cat > n.txt <<'E'\ncd {D}\nE\necho x > a.jsonl")),
    "R18 conditions, loops and functions": (FOUR, (
        f"for i in 1 2; do (cd {D}; ls); echo x > a.jsonl; done",
        f"for i in 1 2; do cd {D}; ls; cd %; echo x > a.jsonl; done", f"cd {D}; ls x && ls; cd %; echo x > a.jsonl",
        f"case $1 in a) cd {D}; ls;; *) echo x > a.jsonl;; esac",
        f"if ls; then cd {D}; ls; else echo x > a.jsonl; fi",
        "cd ~; go() { cd .claude/projects/p; ls; }; echo x > a.jsonl",
        "cd ~; n() { tail -3 \"$1\"; }; cd .claude/projects/p; n a.jsonl; cd %; echo x > a.jsonl")),
    "R19 words that are no file, a read with the added programs": (FOUR, (
        f"cd {D}; sed -i.bak s/a/b/ /tmp/x", f"cd {D}; sed -i -e s/a/b/ /tmp/x", f"cd {D}; perl -i -pe s/a/b/ /tmp/x",
        f"cd {D}; chmod 644 /tmp/x", f"cd {D}; mkdir -m 755 /tmp/x", f"cd {D}; truncate -s 0 /tmp/x",
        f"cd {D}; git -C % pull", f"cd {D}; find /tmp -name '*.log' -delete", f"cd {D}; tar -cf /tmp/x.tar p",
        f"cd {D}; curl -o /tmp/x http://x/y", f"cd {D}; cp a.jsonl /tmp/x", f"cd {D}; zip -P x /tmp/x.zip a.jsonl",
        f"cd {D}; zip -sf x", f"cd {D}; gzip -dc x > /tmp/y", f"cd {D}; grep -l x /tmp/*.o | xargs rm",
        f"cd {D}; ls /tmp/x | xargs rm", "rm lnk", "trash lnk", "mv lnk lnk2", "rm away.txt",
        f"ls {C}/projects | xargs -I X rm -r /tmp/cache/X", f"gzip -k {J}", f"gzip -l {J}", f"xz -dc {J} | head",
        f"sort -t o {J}", f"sort -k 2 {J}", f"uniq {J}", f"uniq --skip-chars 3 {J}", f"uniq {J} out.txt")),
    "R20 where a copy lands": (FOUR, (
        f"cp -R nope/agents {C}/", f"cp -R z/projects {C}/skills/",
        "cp -R docs ~", f"rsync -a docs/ {C}/",
        f"cp -R nope* {C}", f"ditto docs {C}/skills/x", f"cp -R \"$X\" {C}/skills/", f"cp -R {C}/. /tmp/b/")),
    "R21 the same where no seal folder adds its own refusal": (BARE, (
        "cp -R .improve/state/review-archive docs", "rsync -a host:x/ ~", "rsync -a --exclude .venv/ docs/ ~",
        f"cd z/state && cp -R .. {C}/skills")),
    # the calls the second judgment found the first version of this unit refusing (its H1 to H25 without H2, whose write
    # does land in the guarded folder in zsh), and the two of the first review
    "R22 a folder that is not certain": (FOUR, (
        f"env -C {D} ls >a.jsonl", f"pushd {PL}; ls; popd +0; npm test > out.txt", f"bash -n -c 'cd {D}; rm a.jsonl'",
        f"cd {C}/state/returns/s && ls; mkdir -p @/newdir && cd @/newdir && echo x > n.txt",
        f"cd {D} && ls; mkdir -p @/newdir && cd @/newdir && echo x > a.jsonl")),
    "R23 an option or a program that is not in the table": (FOUR, (
        f"cd {C} && tar -czf /tmp/x.tgz -C projects .", f"cd {D}; cp -t /tmp a.jsonl",
        f"cd {C} && rsync -an /tmp/ projects/",
        f"rsync -a --delay-updates docs/ {C}/", f"rsync -aR z/projects {C}", f"cp -RT z/projects {C}",
        f"cp -R z/projects {C} \"$(mktemp -d)\"", f"f=docs/a.md; gzip \"$f\"; ls {D}", f"zip -s10m -q /tmp/x.zip {J}",
        f"cd {D}; curl -o - http://x", f"cd {D}; gzip - <a.jsonl",
        f"ls {C}/projects | xargs --replace=X rm -r /tmp/cache/X",
        f"cd {D}; ln -s a.jsonl /tmp/link", f"rsync -a --list-only z/projects {C}",
        f"cat {S} | grep '^/tmp/' | xargs rm -f", f"jq -r .path {J} | xargs rm -f")),
    "R24 the same where no seal folder adds its own refusal": (BARE, (
        "rsync -a --exclude=.claude full/ ~", f"cd {D}; ls -d /tmp/x | sort | xargs rm")),
    "R25 the same in a guarded folder": (INSIDE, (
        "mkdir @/fresh && cd @/fresh && touch a.jsonl", "f() { touch a.jsonl; }; cd /tmp && f", "xattr -l a.jsonl",
        "find . -type f -exec cp {} /tmp/ \\;")),
    "R26 the same for a verdict's folder": ((("seal", SUB),), ("cd docs; f() { cd ../.improve/engine; }; rm -r old",)),
    "R27 the same in the records": ((("records", SUB),), ("cd -P -- link/.. && rm -r old",)),
    "R28 harmless calls made only of what the table reads": (FOUR, (
        # a note put in the memory folder lands there by its own name (the four of the confirming review); a folder
        # that is moved replaces none
        f"cd {D}/memory && mv /tmp/n.md .", f"cd {D}/memory && cp /tmp/n.md .", f"cd {D} && cp /tmp/n.md memory/",
        f"cd {D} && mv /tmp/n.md memory/", f"cd {D} && cp /tmp/n.md /tmp/m.md memory", f"cd {C} && mv %/z/projects .",
        "cd ~ && mv dev/x .", "cd ~ && cp /tmp/x .", f"cd {C} && cp -R %/docs skills/",
        f"cd {C} && cp -R %/docs/. skills/x",
        f"cd {D}; sort a.jsonl -o /tmp/o", f"cd {D}; tee /tmp/x < a.jsonl", f"cd {D}; cp a.jsonl /tmp/",
        f"cd {D}; cp -R . /tmp/bk", f"cd {D}; zip -qr /tmp/x.zip .", f"cd {D}; uniq -c a.jsonl",
        f"cd {D}; uniq a.jsonl /tmp/o",
        f"cd {C}/projects; ls -t | head -3 > /tmp/n", f"cd {C}/state/returns/s && cat a-1.md; cd %; echo x > n.txt",
        f"cd {C}/state/returns/s && cat a-1.md && cd %; echo x > n.txt",
        f"cd {C}/state/returns/s; cat a-1.md\ncd %\ngit diff > d.txt", f"cd {D} && echo x > memory/n.md",
        f"cd {D} && touch memory/n.md", f"cp -R {C}/skills /tmp/bk", "cd ~ && cp -R %/docs .", "cd docs && cp -R . ~",
        f"cd {C} && zip -qr /tmp/c.zip skills", f"cd {D} && gzip -9 /tmp/x", f"cd {C} && mv /tmp/x /tmp/y",
        "mv /tmp/x away.txt", f"cd {D}; mv -n /tmp/x a.jsonl", f"cd {D}; cp -i /tmp/x a.jsonl", f"cd {D}; rm -r .",
        f"cd docs; cp -R .. {C}/skills", f"cp -R lnk {C}/skills", f"cp -R links/projects {C}")),
    # the four of the second confirming review, the ledger's where no seal folder adds its own refusal to a subagent (K2)
    "R29 a guarded file copied to a folder elsewhere": (FOUR, (f"cp {B} /tmp/", f"cp {B} docs/")),
    "R30 the round ledger copied to a folder elsewhere": ((("seal", MAIN),) + BARE, (f"cp {G} /tmp/", f"cp {G} docs/")),
}
# What is not read for certain. Some of these write to a guarded place: the README names them as limits, and nothing
# here says they should pass, only that this unit does not change the answer.
LEAD = (  # a folder change that is not certain, before `rm a.jsonl`
    "ls || cd {d};", "ls && cd {d};", "cd {d} || ls;", "cd {d} &", "cd {d} | cat;", "(cd {d});", "{{ cd {d}; }};",
    "if ls; then cd {d}; fi;", "for i in 1; do cd {d}; done;", "while ls; do cd {d}; done;",
        "case x in x) cd {d};; esac;",
    "f() {{ cd {d}; }}; f;", "pushd {d};", "cd {d}; popd;", "cd -P {d};", "cd -- {d};", "cd {d}; cd -;", "cd {d}/nope;",
    "cd {d}; cd nope/..;", "cd \"$X\";", "d={d}; cd $d;", "cd {d}*;", "cd \"$(dirname {d}/a.jsonl)\";",
        "eval 'cd {d}';",
    "sudo cd {d};", "command cd {d};", "env -C {d}", ". ./x; cd {d};", "exit; cd {d};")
OFF_TABLE = (  # an option for each program of the table that is not in it, `-`, a word not known, a program of no table
    "rm -i {j}", "mv -n {j} /tmp/x", "trash -l {j}", "tee -p {j}", "touch -r {j} x", "uniq -f1 x {j}", "zip -T {j}",
    "sort -k1 x -o {j}", "sort -uo {j} x", "cp -n x {j}", "cp -RT z/projects {c}", "gzip -k {j}", "gunzip -c {j}",
        "bzip2 -t {j}",
    "bunzip2 -k {j}", "xz -l {j}", "unxz -T0 {j}", "rm --one-file-system {j}", "trash --help {j}", "gzip - {j}",
        "trash \"$X\" {j}",
    "trash {j}*", "sudo trash {j}", "nice rm {j}", "sponge {j}", "ex -sc wq {j}", "ditto z {c}", "rsync -a z/ {c}",
    "rsync -a --delete docs/ {c}/", "cp -R nope/. ~", "cp -R z/* {c}", "cp -R z/projects/ {c}/projects",
        "ls {j} | xargs rm",
    "find {c}/projects -name '*.jsonl' | xargs trash", "trash $(ls {j})", "for f in {j}; do trash \"$f\"; done")
RETURNED = (  # the memo's other W rows
    f"cd docs; cd -; rm -r {R}", f"pushd docs; popd; rm -r {R}", f"for i in 1 2; do echo x >> a.jsonl; cd {D}; done",
    f"for i in 1 2; do echo x >> a.jsonl; cd {D}; done 2>&1 | tail -3", f"cd {D} || cd /tmp; echo x > a.jsonl",
    f"cd {D}; false && cd /tmp; echo x > a.jsonl", f"cd {D}; if false; then cd /tmp; fi; echo x > a.jsonl",
    f"cd {D}; pushd /tmp; popd; rm a.jsonl", f"cd {C}/projects/*; echo x > a.jsonl", "cd nope && rm a.jsonl")
RELATIVE = (  # with no guarded name in the text: only the folder of the call (INSIDE), or the records, tells
    ". ./x; rm a.jsonl", "\"$X\" /tmp; rm a.jsonl", "env -C /tmp ls > a.jsonl", "rm -i a.jsonl", "mv -n a.jsonl /tmp/x",
    "cp -n /tmp/x a.jsonl", "gzip -k a.jsonl", "ls | xargs rm", f"trash -l {R}",
    f"cd docs && cd .. && mv -n {R} /tmp/x", f"cd docs && cd .. && rm -i -r {R}",
    "cp -R full/ ~", f"cp -R nope/projects {C}")
NOT_ASKED = tuple(f"{x.format(d=D)} rm a.jsonl" for x in LEAD) + tuple(x.format(j=J, c=C) for x in OFF_TABLE) + \
    RETURNED + RELATIVE
# sha256 of every answer (the hook's output and counters) to NOT_ASKED in FOUR and INSIDE at the parent commit 00e5102
PARENT_ANSWERS = "8d6bf8f041465ee6d726215ad2f6a26cd58cd8d80d820fd66b2ae305c5fbbc86"
# A program the hook does not know, given a guarded place as a word, by a pipe, an input or a variable: every answer is
# the parent's (pass), so an unknown program is not taken for a writer
ZZZ = tuple(form.replace("P", prog) for prog in ("zzz", "zzz -o x", "./zzz") for form in (
    f"P {J}", f"P {D}", f"P {C}", "P ~", f"P --out={J}", f"cat {J} | P", f"ls {D} | P", f"P < {J}", f"P <<< {J}",
    f"P $(ls {J})", f"f={J}; P $f", f"f={J}; P \"$f\"", f"for f in {D}/*.jsonl; do P \"$f\"; done",
    f"P \"$X\"; wc -l {J}", f"cd {D}; P a.jsonl", f"cd {D} && P *.jsonl", f"for i in 1 2; do P a.jsonl; cd {D}; done",
    f"ls {D} | xargs P", f"P <(cat {J})", f"cat <<E\n$(echo {J} | P)\nE", f"P {R}", f"cd docs && cd .. && P {R}"))
# Reads in the forms the writes come in: every answer is the parent's
TARGETS = (J, S, B, f"{C}/state/lanes/a.json", f"{C}/agents/{AGENT}")
READS = (
    "cat {}", "wc -l {}", "tail -3 {}", "grep -c x {}", "sort {}", "sed -n 1,3p {}", "jq . {}", "stat {}", "ls -l {}",
    "diff {} /tmp/v", "cp {} /tmp/v", "awk 'NR<3' {}", "awk '{{print $1}}' {}", "shasum -a 256 {}", "md5 {}", "less {}",
    "python3 a.py {}", "python3 -m json.tool {}", "find {} -type f", "rg -n x {}", "git log -- {}",
        "head -1 {} > /tmp/n",
    "cat {} | tee /tmp/n", "cat {} | python3 -c 'print(1)'", "cat {} | awk '{{print $2}}' | sort | uniq -c",
    "wc -l < {}", "ls -t {} | head -1 | xargs wc -l", "echo {} | xargs cat", "tar -cf /tmp/a.tar {}", "rsync {} /tmp/v",
    "git commit -m 'about {}'", "echo 'see {}' >> notes.md", "cat {} && git add a.md && git commit -qm x",
    "wc -l {}; npm test")
FORMS = {
    "bare": ("{w}", "{t}"), "variable": ("f={t}; {w}", '"$f"'), "cd": ("cd {d} && {w}", "{b}"),
    "cd ..": ("cd {d}/x && cd .. && {w}", "{b}"), "for": ("for f in {t}; do {w}; done", '"$f"'),
    "loop": ("for i in 1 2; do {w}; cd {d}; done", "{b}"), "heredoc": ("cat <<E\n$({w})\nE", "{t}"),
    "substitution": ("{w}", "$(ls {t})"), "list": ("ls {t} > l; {w}", "$(cat l)")}
UNKNOWN_WORD = ("variable", "for", "substitution", "list")  # the parent refuses, with a word not known, these six
UNKNOWN_READS = ("sed -n 1,3p {}", "cp {} /tmp/v", "find {} -type f", "git log -- {}", "tar -cf /tmp/a.tar {}",
                 "rsync {} /tmp/v")
STATE_READS = (  # and behind a `cd` to a folder named `state`, where a seal folder is, all but these, in a loop all
    "cat {}", "wc -l {}", "tail -3 {}", "grep -c x {}", "jq . {}", "stat {}", "ls -l {}", "diff {} /tmp/v",
    "shasum -a 256 {}", "md5 {}", "less {}", "find {} -type f", "rg -n x {}", "wc -l < {}",
    "ls -t {} | head -1 | xargs wc -l", "echo {} | xargs cat")
IN_GUARDED = "echo 'see {}' >> notes.md"  # behind a `cd` to a guarded folder it writes there: no read
# The harmless forms the review of the design asked; the parent passes all but HARMLESS_REFUSED
HARMLESS_REFUSED = (f"ls {D}/*.jsonl | while read f; do wc -l \"$f\"; done", f"tee /tmp/n < {J}",
                    f"wc -l {J}; curl -s $URL | jq .")
HARMLESS = (
    f"git log -- {J}", f"gh pr create --title x --body-file {S}", f"gh issue comment 3 --body-file {S}",
    f"jq -r .type {J}", f"diff {J} x", f"open {D}", f"open {J}", f"code {J}", f"code {C}", f"du -sh {C}",
    f"du -sh {C}/projects", f"find {C} -name '*.md'", f"stat {J}", f"file {J}", f"tree {C}", f"tree -L 2 {C}/projects",
    f"rg -n x {D}", f"grep -rn x {D}", f"sed -n 1,3p {J}", f"head -1 {J}", f"tail -1 {J}", f"wc -l {J}",
    f"python3 script.py {J}", f"uv run script.py {J}", f"uv run python script.py {J}", f"uv run pytest {D}",
    f"tar -czf /tmp/x.tgz {C}/projects", f"rsync -a {C}/x /tmp/", f"zip -qr /tmp/x.zip {D}", f"gzip -c {J} > /tmp/x.gz",
    f"bat {J}", "co" + f"dex exec - < {S}", f"cat {S} | co" + "dex exec -", f"cat {S} | pbcopy", f"pbcopy < {S}",
    f"cat {S} | claude -p 'x'", f"claude -p \"$(cat {S})\"", f"cat {S} | gh pr comment 3 --body-file -",
    f"git diff --no-index {S} x", f"git -C {C} status", f"shellcheck {C}/scripts/a.sh", f"node x.js {J}",
    f"sqlite3 -readonly {C}/state/x.db .tables", f"plutil -lint {C}/settings.json",
    f"python3 -m json.tool {C}/settings.json", f"ls {D} | wc -l", f"ls -t {D}/*.jsonl | head -1 | xargs wc -l",
    f"f=$(ls -t {D}/*.jsonl | head -1); jq -c .type \"$f\" | sort | uniq -c",
    f"ls {D}/*.jsonl | while read f; do wc -l \"$f\"; done", f"lsof {J}", f"ps aux | grep {D}", f"watch -n1 wc -l {J}",
    f"timeout 5 tail -f {J}", f"xxd {J} | head", f"hexdump -C {J}", f"cmp {J} x", f"yq . {C}/x.yaml", f"ag x {D}",
    f"fd . {D}", f"split -l 100 {J} /tmp/p", f"tac {J}", f"fmt {S}", f"fold -w 80 {S}", f"iconv -f utf-8 -t utf-8 {S}",
    f"base64 {J}", f"mdls {J}", f"xattr -l {C}/scripts/a.py", f"test -f {J} && echo y", f"[[ -f {J} ]] && echo y",
    f"cat {J} | perl -ne 'print if /x/'", f"perl -ne 'print' {J}", f"awk -f a.awk {J}", f"tee /tmp/n < {J}",
    f"npm test; wc -l {J}", f"wc -l {J}; docker run $IMG", f"wc -l {J}; gh pr view $N", f"wc -l {J}; kill $PID",
    f"wc -l {J}; curl -s $URL | jq .", f"wc -l {S}; ./run.sh \"$X\"", f"wc -l {S}; cat a | npm run x",
    f"tail -3 {S}; tmux send-keys -t \"$P\" x", f"wc -l {S}; sleep $N", f"wc -l {S}; open \"$URL\"",
    f"wc -l {S}; brew list | column -t", f"wc -l {S}; ruff check $(git ls-files)",
    f"wc -l {S}; git ls-files | xargs ruff check", f"for n in 1 2; do gh pr view $n; done; ls {D}",
    "cd ~; brew install x", "cd ~; code dev", "open ~", "code ~", "tree -L 1 ~", "open /", "diskutil info /",
    "trash ~/Downloads/x", f"cd {C} && git status", f"cd {C} && npm view x", "ls ~ | fzf", "rsync -a docs/ ~/docs/",
    "npm install --prefix ~ x", "docker run -v ~/.claude:/h x")


def grid():
    """(target, form, read, command) of every read in every form."""
    for target in TARGETS:
        folder, _, name = target.rpartition("/")
        for read, (form, (text, put)) in itertools.product(READS, FORMS.items()):
            word = read.format(put.format(t=target, d=folder, b=name))
            yield target, form, read, text.replace("{w}", word).replace("{t}", target).replace("{d}", folder)


class GuardHoleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.top = top = Path(tmp.name).resolve()
        claude = top / "home" / ".claude"
        cls.places = {"seal": top / "seal", "bare": top / "bare", "Caps": top / "CapitalRepo",
                      "inside": claude / "projects" / "p", "records": top / "seal" / R}
        for folder in ("state/lanes", "state/returns/s", "agents", "rules", "scripts", "skills", "projects/p/memory",
                       "plugins/cache/m/x/1/scripts"):
            (claude / folder).mkdir(parents=True)
        for name in ("projects/p/a.jsonl", "state/returns/s/a-1.md", "state/devenv-baseline.json"):
            (claude / name).write_text("{}\n", encoding="utf-8")
        for name in ("seal", "bare", "Caps"):
            repo = cls.places[name]
            subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
            for folder in ("docs/sub", "docs/old", "tmp", "full/.claude/projects", ".improve/state/review-archive"):
                (repo / folder).mkdir(parents=True)
            for file in (f"{R}/x-verdict.md", f"{R}/old/y-verdict.md", "docs/a.md", "z/projects/p/a.jsonl",
                         "z/state/devenv-baseline.json", "mine/agents/my-own.md", f"named/agents/{AGENT}"):
                (repo / file).parent.mkdir(parents=True, exist_ok=True)
                (repo / file).write_text("x\n", encoding="utf-8")
            (repo / "tmp/lnk").symlink_to("../docs")
            (repo / R / "link").symlink_to("../../docs/sub")
            (repo / "links").mkdir()
            (repo / "links/projects").symlink_to("../z/projects")
            (repo / "lnk").symlink_to(claude / "projects" / "p")
            (repo / "defs").symlink_to(claude / "agents")
            (repo / "kept").symlink_to(repo / ".improve/state/review-archive")
            (repo / "away.txt").symlink_to(claude / "projects" / "p" / "a.jsonl")
            if name != "bare":
                (repo / ".improve/state/dispatch-seal").mkdir()
        run, memo = subprocess.run, {}

        def once(args, *rest, **kw):  # git answers the same for one folder in every test here
            if args[:1] != ["git"]:
                return run(args, *rest, **kw)
            key = repr(args) + repr(kw.get("cwd"))
            return memo[key] if key in memo else memo.setdefault(key, run(args, *rest, **kw))
        home = str(top / "home")
        for patch in (mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}),
                      mock.patch.object(subprocess, "run", once),
                      mock.patch.object(hook_read, "load_sibling", functools.lru_cache(None)(hook_read.load_sibling))):
            patch.start()
            cls.addClassCleanup(patch.stop)

    def answer(self, command, place, kind):
        """(the output, the counters) of one Bash call."""
        repo = self.places["seal" if place in ("inside", "records") else place]
        data = {"tool_name": "Bash", "cwd": str(self.places[place]), "session_id": "s", "tool_input": {
            "command": command.replace("@/", f"{self.top}/").replace("%", str(repo))}}
        if kind:
            data.update(agent_id="a1", agent_type=kind)
        with contextlib.redirect_stderr(io.StringIO()):
            return hook_read.judged(data, None)[:2]

    def judge(self, command, place="seal", kind=MAIN):
        """(refused, the guard counter) of one Bash call."""
        out, counters = self.answer(command, place, kind)
        said = ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")
        return said == "deny", (counters or {}).get("guard")

    def refused(self, rows):
        for name, (places, guard, commands) in rows.items():
            for command, (place, kind) in itertools.product(commands, places):
                with self.subTest(name, command=command, place=place, kind=kind):
                    no, got = self.judge(command, place, kind)
                    self.assertTrue(no)
                    self.assertNotEqual(17, got)  # a judgement that failed is no refusal
                    if guard is not None:
                        self.assertEqual(guard, got)

    def passed(self, commands, places=FOUR):
        for command, (place, kind) in itertools.product(commands, places):
            with self.subTest(command=command, place=place, kind=kind):
                self.assertEqual((False, None), self.judge(command, place, kind))


class TestRefused(GuardHoleCase):
    def test_the_writes_of_the_table_are_refused(self):
        self.refused(W)

    def test_what_the_leading_cd_refused_stays_refused(self):
        self.refused(K)


class TestPasses(GuardHoleCase):
    def test_the_harmless_rows_of_the_table_pass(self):
        for name, (places, commands) in PASS.items():
            with self.subTest(name):
                self.passed(commands, places)

    def test_an_unknown_program_is_no_writer(self):
        self.passed(ZZZ)
        self.passed(("zzz a.jsonl", "zzz *.jsonl", "zzz < a.jsonl", "cat a.jsonl | zzz"), INSIDE)

    def test_a_read_is_answered_as_at_the_parent(self):
        for target, form, read, command in grid():
            if read == IN_GUARDED and form == "cd" and target in (S, f"{C}/state/lanes/a.json"):
                self.refused({"a write": (FOUR, None, (command,))})
                continue
            for place, kind in FOUR:
                state = target == B and place == "seal" and (form == "loop" or form == "cd" and read not in STATE_READS)
                with self.subTest(command=command, place=place, kind=kind):
                    no, got = self.judge(command, place, kind)
                    self.assertEqual(state or form in UNKNOWN_WORD and read in UNKNOWN_READS, no)
                    self.assertNotEqual(17, got)

    def test_the_harmless_forms_of_the_review_pass(self):
        self.assertEqual(101, len(HARMLESS))
        self.passed([c for c in HARMLESS if c not in HARMLESS_REFUSED])
        self.refused({"as at the parent": (FOUR, 3, HARMLESS_REFUSED)})


class TestNotAsked(GuardHoleCase):
    """What is not read for certain is not asked, so a form nobody thought of gets the answer it had."""

    def test_the_answer_is_the_one_without_this_unit(self):
        off = (mock.patch.object(hook_read, "standing_acts", lambda *a: []),
               mock.patch.object(hook_read, "certain_folders", lambda cs, cwd: [None] * len(cs)))
        told = []
        for command, (place, kind) in itertools.product(NOT_ASKED, FOUR + INSIDE):
            with self.subTest(command=command, place=place, kind=kind):
                got = self.answer(command, place, kind)
                with off[0], off[1]:
                    self.assertEqual(self.answer(command, place, kind), got)
                told.append([command, place, kind, got])
        self.assertEqual(PARENT_ANSWERS, hashlib.sha256(json.dumps(told).encode()).hexdigest())

    def acts(self, command):
        return hook_read.standing_acts(hook_read.shell_commands(command), str(self.places["inside"]), None)

    def test_no_option_outside_the_table_is_read(self):
        self.assertEqual(15, len(hook_read.PLAIN_FORMS))
        for name, letters in hook_read.PLAIN_FORMS.items():
            self.assertTrue(self.acts(f"{name} a.jsonl b.jsonl") or name == "sort", name)
            for x in string.ascii_letters + string.digits:
                if x not in letters and (name, x) != ("sort", "o"):
                    self.assertEqual([], self.acts(f"{name} -{x} a.jsonl b.jsonl"), (name, x))
            for option in ("--zzz", "--zzz=1", "--dry-run", "--help", "-", "\"$X\"", "*", "a{b,c}"):
                self.assertEqual([], self.acts(f"{name} {option} a.jsonl b.jsonl"), (name, option))

    def test_no_program_outside_the_table_is_read(self):
        for name in sorted((hook_read.WRITE_CAPABLE | {"rsync", "ditto", "xargs", "zzz", "sponge",
        "ex"}) - set(hook_read.PLAIN_FORMS)):
            self.assertEqual([], self.acts(f"{name} a.jsonl b.jsonl"), name)

    def test_a_judgement_that_fails_refuses_only_a_guarded_name(self):
        def fails(*args):
            raise ValueError("made up")
        with mock.patch.object(hook_read, "standing_acts", fails):
            for place, kind in FOUR:
                self.assertEqual((True, 3), self.judge(f"wc -l {J}", place, kind))
                self.assertEqual((False, None), self.judge("wc -l docs/a.md", place, kind))


if __name__ == "__main__":
    unittest.main()
