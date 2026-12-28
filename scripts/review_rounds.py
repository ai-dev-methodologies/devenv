#!/usr/bin/env python3
"""Review round ledger: one row per review verdict, so a gate can count the rounds of each review target.

  review_rounds.py record <dir> <verdict file> [--key K] [--home DIR] [--from-file SAVED --line2 TEXT]
  review_rounds.py status <dir> [--key K] [--home DIR]

`record --from-file SAVED --line2 TEXT` first copies a return the return gate saved (hook_return.py) into the verdict
file, byte for byte, then records it as below, so the main session never writes the verdict text again. SAVED must be a
regular file under `<state folder>/returns/` once both paths are resolved (the state folder is `DIR/.claude/state` with
`--home DIR`, else devenv_state.default_root()); TEXT must equal SAVED's second line (the second line of the return the
main session received, so a summary or another round's saved return is not taken); SAVED must hold no line that starts
with `full text:` (a short return after a send-back; the refusal names the line). SAVED's name is the name of its own
entry in its folder (the entry with the same st_dev and st_ino), not the letters the caller typed, so a volume that
ignores case cannot turn `-rewrite.md` or `.md` into another name; it must not be `<agent_id>-<n>-rewrite.md`, the
reply the gate saved right after it sent the agent back for length (the refusal says to pick the agent's earlier
`<agent_id>-<n>.md` or to record without --from-file); when it is `<agent_id>-<n>.md`, no earlier saved return of the
same agent in SAVED's own folder (a lower number, either name, a regular file by lstat and opened with O_NOFOLLOW, so
a link, FIFO or folder is never opened; one over READ_MAX bytes, or one that cannot be read or decoded as UTF-8 with
surrogatepass, is skipped) may have the same second line and more bytes (the refusal names that file); the verdict
file must not exist (the refusal says to record it without --from-file when an earlier call copied it and then
failed; for a structure key, which is never recorded without --from-file, it says to remove the file and run the same
record command again). Otherwise nothing is copied or recorded (exit 2). SAVED stays where it is. The caller picks SAVED: the path a
send-back or a `full text:` line names, else the `returns/<session_id>/<agent_id>-<n>.md` whose first lines are the
return's.

The ledger is `<improve_root>/state/review-rounds.tsv`, with improve_root from `rules_layer.py paths` in strict mode
and from the main worktree (as review_exempt.py finds its file), so a linked worktree reads and writes the same file.
One row per recorded verdict, tab-separated, after a `#` header line:

  <key> TAB <round> TAB <H> TAB <M> TAB <L> TAB <sha256 of the verdict> TAB <UTC time YYYY-MM-DDTHH:MM:SSZ> TAB <copy>

`record` reads the counts from the verdict's second line, `H <n> · M <n> · L <n>` (the line every review role
returns), and refuses a verdict without it. The key is the verdict file's name without `.md` and without a
`-verdict` ending (`plan-review-verdict.md` is `plan-review`), or `--key`; a `-verdict.r<N>.md` ending (N from 1)
names the next round of the same review lane, so `plan-review-verdict.r2.md` is `plan-review` too, and a second lane
writes its own name (`plan-judge-verdict.md` is `plan-judge`). The key uses the exemption keys' characters
(letters, digits and `._:/@+-`, at most 200). The round is the number of rows with that key plus one. A verdict whose
bytes already have a row of the same key writes nothing: the same file recorded twice is one round (the same bytes
under another key are that key's round). Counts above 999999 are refused (exit 2): the ledger holds at most six
digits. Each new row keeps a copy of the verdict bytes at `<improve_root>/state/review-archive/<h>-r<round>.md`, where
<h> is the first 32 hex digits of the key's sha256 (a fixed length that fits a file name, and keys that differ only in
case stay apart on a file system that ignores case; the row's last cell is that path under the state folder), so the
next round overwriting the verdict file loses nothing; a copy that is already there with other bytes is never
overwritten (exit 5, no row).

Every file here is opened below the repository's toplevel one folder at a time without following a link: a link (or
a file where a folder belongs) anywhere in `<improve_root>/state/...` is an error (exit 5) and nothing is read or
written through it, so the ledger cannot be pointed at a file outside the repository.

Running rounds: the Agent gate reserves the round it lets through in `<improve_root>/state/review-running.tsv`
(RUNNING_NAME), under the same lock as the ledger, so a second call of the same key cannot run the same round
alongside it. A reservation ends when the key's recorded rounds reach it. Until then a reservation whose verdict file
changed (the reviewer wrote it) holds, and the gate refuses every next call of that key with "record it first"; a
reservation past the cap (a confirmation or an exempted round) holds too, so neither lapses with time. Only a
reservation within the cap whose verdict file is unchanged also lapses RESERVE_SECONDS after it was made (a reviewer
that ended without writing). The user may delete the file by hand outside the session to lift a reservation sooner;
that lifts every key's reservations. A verdict written to clear a round that never ran would count as a round no
reviewer ran.

A call that never started its lane: another hook, the user or Claude Code can refuse a call the Agent gate let through.
A reservation's session cell therefore holds `<session> <tool_use id> <session record>` (call_ref: the record that gets
the call's result, a subagent's own for its call; the session alone when the hook's input does not name them). Where the
gate would refuse the next call of the key for a reservation whose verdict file is unchanged, never_started reads that
record: when the call's result is an error and no lane of the call exists, the reservation is let go and the next call
reserves the round for itself. A lane that started, a call without a result, a named call whose session ended before its
result was recorded (its lane may run in a split pane, with no file there) and what cannot be read keep it.

Second judgment: round 1 of a key that ends in `-judge` (JUDGE_SUFFIX, case ignored; the key of
`<name>-judge-verdict.md`) is recorded only when the running rounds file holds the Agent gate's reservation of that
key's round 1, which the gate leaves only for a call of the project's second-judgment lane (hook_agent.py rule 6). A
key that already has a recorded row takes its later rounds without one (a confirmation round woken by a message). A
verdict file whose own key ends in `-judge` is recorded under that key only: `--key` naming another key for it is
refused, so `--key` cannot turn the check off. Where the Agent gate is off (hook_agent.gate_on false, or the repository
listed with agent-gate under `## project-off`), judged from `~/.claude` of the home folder (Path.home(), never
`--home`), the check is off; where its state cannot be read, or where HOME is not the account's home folder
(review_exempt.account_home), it holds. A refusal is exit 2 and is judged before anything is read, copied or written
(judge_round_problem).

Second judgment on the outside review tool: where the project's `## second-judgment` lane is `cross-critic`
(rules_layer SECOND_JUDGMENT_OUTSIDE, read for <dir>), the Agent gate reserves no round, and every round of a `-judge`
key is judged by outside_judge_problem instead of the rule above, whether the gate is on or off and whether round 1 is
recorded: the verdict file `<name>-judge-verdict.md` (round N: `<name>-judge-verdict.r<N>.md`) maps to the
cross-verify runner's name `<name>-judge` (`<name>-judge-r<N>`), which must be of the runner's form
`^[a-z0-9][a-z0-9-]*$`. The verdict file's round (no `.r`: 1) must be the key's recorded rounds plus one, and that
round passes what the Agent gate judges before a judge lane's round: the structure gate (gate_problem), then the cap
with the user's exemption for a round past it (hook_agent.cap_problem). In the runner's area `<verdict folder>/.xv`
(XV_AREA), the runner's ledger `<stem>-xv-ledger.jsonl` of that name must hold exactly one completed stage 1
attempt-end line, and the verdict file's bytes must hash to its answer_sha256 (the ledger is the one trust anchor). A
verdict file that is not there yet is made from the runner's stage 1 output in that area (never over a file or
through a link) when those bytes pass the same check, then recorded. A verdict file whose bytes already have a row of
its key is `already recorded`, as for any key. With --from-file, another verdict file name, or a name that is not of
that form, the record is refused (exit 2) and nothing is written. Any other lane value, one that cannot be used
included, keeps the rule above.

After recording it prints the next step: `next: proceed` (H 0), `next: fix pass, then review round <r+1> of <cap>`
(H above 0, rounds left), the confirmation line (H above 0 in the round that reaches the cap): one confirmation round
<r+1> checks only that these findings are closed and is not counted against the cap, or the cap line (H above 0 past
the cap): another round needs the user's yes, kept with review_exempt.py for round <r+1>. The cap is `rounds: <n>`
in `## review-rounds` (rules_layer.rounds_cap, ROUNDS_RANGE, engine default ROUNDS_DEFAULT): the user layer sets it, for
every repository or with `<absolute path>: rounds <n>` for one, the project layer may only lower it (a project file is
in the repository the model edits), and a bad value keeps the layer below with a warning on stderr. The Agent gate
(hook_agent.py) reads the same ledger and cap.

Structure review (unit_state): a key's unit is the key without one `-goal`, `-judge` or `-structure` ending
(UNIT_ENDINGS), so a goal review, a review and a second judgment of one unit count together. The rows of the unit, in
their recorded order, with H above 0 since the unit's last structure verdict (key `<unit>-structure`) recorded while
the state stood are counted; at the third (STRUCTURE_AT) the unit needs a structure review, and the next step names
the structure review and its verdict file (`<unit>-structure-verdict.md`, then `.r<n>`) instead of a fix pass, a
confirmation round or an exemption, also when the same bytes are recorded again and for any later verdict of the unit.
A structure verdict is recorded only with --from-file from a saved return under the account's home folder
(review_exempt.account_home; --home must be that folder or left out, and HOME is not followed), and only when it
holds its five parts (structure_problem): the first line (a structural cause found or none), a finding line per H of
each counted verdict, a common cause, two options other than fixing it once more (when found) and a pick. That check
runs before the verdict file is written, so a refused structure verdict leaves no file and the same lane's next saved
return can be recorded; an earlier larger saved return of the same agent that fails the check does not refuse it.
Before that, the lane must be new (new_lane_problem), judged by its agent id's first start: K, a structure key is
recorded only under its verdict file's own key (`--key` naming another key for it is refused); N, the id (read from
the saved return's name, `a<name>-<16 hex digits>`) first started, by the SubagentStart markers of every session in
`lanes/started/` of the account's state folder, after the second of the newest recorded verdict of the
unit's own, `-goal` and `-judge` keys; D, the newest line of that name at or before that start in the Agent gate's
lane record `<improve_root>/state/lane-units.tsv` names this verdict file. A lane that fails is refused with nothing
written, and a new lane under a new name is dispatched instead.
Recorded while the state stands, it starts the count again and the next step asks for the chosen option line in
main-<unit>.md (and the user's decision from the second structure review of a unit on). The Agent gate does not read
this state yet. The `next: structure review` line and the structure gate's refusal end with one sentence naming
`dispatch_check.py plan <area> <unit> --role structure` (it prints the counted verdicts and the path) and the return
rules of a structure verdict, STRUCTURE_RETURN_RULES, the only copy of them.

Structure gate (gate_problem; the Agent gate calls it for an `Order file:` order and a `Verdict file:` round, and
`dispatch_check.py order` for a seal, a reseal and `--dry-run`), in order: a key that ends in `-structure` passes; a
review key whose unit has a closed marker `<improve_root>/state/dispatch-seal/<unit>.closed` passes (an order name is
judged even then); a unit that needs a structure review is refused unless the user's word opens it; after a structure
verdict the chosen option line of its round in main-<unit>.md is needed, and from the unit's second structure review on
also the user's decision: an exemption row of key `<unit>-structure-decision` (DECISION_ENDING) for the number of its
structure reviews that review_exempt.py check --require-key-in-question takes. The user's word is such a row of key
`<unit>-structure-open` (OPEN_ENDING) for round n, n - 1 or n - 2, n being the number of the unit's rows with H above 0
in the whole ledger: it keeps the unit open for two more verdicts with H and it stands again at the third, and an
answer from an earlier time the unit stood does not open it again. `user-open:` in `## review-rounds` of the project
layer turns that way off, read from the main worktree's project layer file whoever calls: no file or no line naming
user-open keeps it on (the engine default), one `user-open: on` line in `## review-rounds` of a devenv.local.md too,
and `off`, any other value or spelling, two lines, the older file name or an unreadable file turn it off; when two or
more lines name user-open, the refusal says so. A `user-open:` line in `## review-rounds` of the user layer is not
read.

`status` prints `<key> TAB <rounds> TAB r1 H h · M m · L l, ...` per key, then `cap: <n>`.

The finding lines are never read by `record`. evidence_lines is the one reader of the H finding line the
review and judge definitions ask for, and hook_return.py's return gate uses it: `{H, …}` at the start of the
line (H_LINE: after an optional `- `, a round tag such as `[H new]` allowed before the `{` or right after it),
its outer `}` ending the line but for one mark such as `(read)`, and the next line none, blank, a `#` heading or
another finding line's head (NEXT_HEAD); a field is `regress:`, `quote:`, or `class:` with `origin:` in that
line (EVIDENCE_RE).

Exit codes (one `review_rounds: <reason>` line on stderr for every code but 0):
  0  record: written, or already recorded · status: printed
  2  usage: a missing or unknown argument, a folder that does not exist, a verdict that cannot be read as UTF-8 or
     has no `H <n> · M <n> · L <n>` second line, or a key that is not a key; with --from-file also a saved return
     outside the returns folder or not a regular file, a --line2 that is missing or differs, a rewrite name, an earlier
     larger saved return with the same second line, or a verdict file that is already there; round 1 of a `-judge` key
     with no reservation, or a `-judge` verdict file recorded under another key; where the second-judgment lane is the
     outside review tool, a `-judge` round the runner's ledger does not back; a structure verdict whose lane is not
     new (new_lane_problem), or a structure key that is not its verdict file's own key
  3  configuration: the paths do not resolve (rules_layer.py paths --strict --main-worktree), or not in git
  5  ledger: unreadable, a line that does not parse, or a kept copy with other bytes; the lane record or the start
     marker a link or unreadable
Exit 4 is left out: the fixed entry script ~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import argparse
import calendar
import contextlib
import errno
import hashlib
import importlib.util
import json
import math
import os
import re
import shlex
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
STATE_PART = "state"
LEDGER_NAME = "review-rounds.tsv"
ARCHIVE_NAME = "review-archive"
RUNNING_NAME = "review-running.tsv"
RETURNS_PART = "returns"  # <state folder>/returns/: the return gate's saved returns (hook_return.py)
# a saved return's name, the same shape as hook_return.SAVED_NAME: <agent>-<n>.md, or <agent>-<n>-rewrite.md for the
# reply saved right after a send-back
SAVED_PARTS = re.compile(r"(?P<agent>[A-Za-z0-9_-]{1,128})-(?P<n>[0-9]+)(?P<rewrite>-rewrite)?\.md")
READ_MAX = 1024 * 1024  # an earlier saved return over this many bytes is not read (hook_return.SAVE_MAX)
AGENT_ID_RE = re.compile(r"a(.+)-[0-9a-f]{16}")  # a named lane's agent id, as hook_agent.message_problem reads it
RUNNING_HEADER = "# devenv running review rounds: key, round, verdict path, sha256 of the verdict then or -, session, epoch\n"
RESERVE_SECONDS = 3600  # a reserved round lapses after this; provisional value, listed for the user to confirm
CALL_RE = re.compile(r"[A-Za-z0-9_.-]{1,200}")  # a tool_use id or an agent id (call_ref)
COUNT_MAX = 999999  # NUMBER_RE holds six digits
COPY_HASH = 32  # hex digits of the key's sha256 in a kept copy's name
HEADER = "# devenv review rounds: key, round, H, M, L, sha256 of the verdict, UTC time, kept copy; one row per verdict\n"
KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")  # the exemption keys (review_exempt.KEY_RE)
COUNT_RE = re.compile(r"H (\d+) · M (\d+) · L (\d+)")
# The H finding line the review and judge definitions ask for (evidence_lines): `{H,` at the very start of the line,
# after an optional `- `, with a round tag allowed before the `{` or right after it, and the finding's outer closing
# `}` at the end of the line (only a space and one mark in parentheses such as `(read)` may follow it). The finding is
# that one line; any other line is no such line.
ROUND_TAG = r"\[H (?:new|not closed|same cause)\]"
H_LINE = re.compile(rf"(?:- )?(?:{ROUND_TAG} *)?\{{ *(?:{ROUND_TAG} *)?H *,.*\}}(?: +\([a-z]+\))? *$")
# A line that may follow such a line when that line is the whole finding: none, a blank line, a `#` heading, or the head
# of another finding line (`{`, `- {`, a round tag then `{`); any other text there continues the finding.
NEXT_HEAD = re.compile(rf"(?:- )?(?:{ROUND_TAG} *)?\{{")
EVIDENCE_RE = re.compile(r"(?<![A-Za-z0-9_-])(regress|quote|class|origin):")
LINES_SHOWN = 10  # line numbers shown_lines names
ROUND_RE = re.compile(r"[1-9][0-9]{0,5}")
NUMBER_RE = re.compile(r"0|[1-9][0-9]{0,5}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
UTC_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
VERDICT_SUFFIX = "-verdict"
JUDGE_SUFFIX = "-judge"
XV_STAGE = 1  # the cross-verify runner's stage whose answer is a second judgment on the outside review tool
# The runner's area beside the verdict file: a dot folder, which the closing check passes over as tool state, so the
# runner's files under the order's name do not stand in the order's area folder
XV_AREA = ".xv"
NUMBERED_RE = re.compile(r"(.+)-verdict\.r[1-9][0-9]*\.md")  # the next round of the same review lane
SECTION = "review-rounds"
# A key without one of UNIT_ENDINGS is its unit; `<unit>-structure` is the key of the unit's structure verdict; at
# STRUCTURE_AT verdicts with H of one unit since its last structure verdict the unit needs a structure review.
UNIT_ENDINGS = ("-goal", "-judge", "-structure")
STRUCTURE_ENDING = "-structure"
STRUCTURE_AT = 3
# The end of the N check's refusal for a start not after a readable row time (not the start-marker refusals, not a row
# time that cannot be read) and of the changed-while refusal: the new lane they send to may be refused by the Agent
# gate while the refused lane's reserved round runs (hook_agent.round_problem); another refusal may come first.
LANE_HELD = (". If the Agent gate refuses the new lane because the round reserved for the refused lane is still "
             "running, that refusal says when the round lapses or how it is cleared")
# The labels of a structure verdict and of the chosen option line, Korean written as named escapes so this file holds
# no Korean letters (tests/test_docs.py keeps Korean out of the engine): found "a structural cause", none "no
# structural cause", finding, common cause, option, cost, pick, again "fix it once more", chosen.
KO_STRUCTURE = {
    "found": "\N{HANGUL SYLLABLE GU}\N{HANGUL SYLLABLE JO} \N{HANGUL SYLLABLE WEON}\N{HANGUL SYLLABLE IN} "
             "\N{HANGUL SYLLABLE ISS}\N{HANGUL SYLLABLE EUM}",
    "none": "\N{HANGUL SYLLABLE GU}\N{HANGUL SYLLABLE JO} \N{HANGUL SYLLABLE WEON}\N{HANGUL SYLLABLE IN} "
            "\N{HANGUL SYLLABLE EOBS}\N{HANGUL SYLLABLE EUM}",
    "finding": "\N{HANGUL SYLLABLE JI}\N{HANGUL SYLLABLE JEOG}:",
    "cause": "\N{HANGUL SYLLABLE GONG}\N{HANGUL SYLLABLE TONG} \N{HANGUL SYLLABLE WEON}\N{HANGUL SYLLABLE IN}:",
    "option": "\N{HANGUL SYLLABLE GU}\N{HANGUL SYLLABLE JO} \N{HANGUL SYLLABLE AN}",
    "cost": "\N{HANGUL SYLLABLE DAE}\N{HANGUL SYLLABLE GA}:",
    "pick": "\N{HANGUL SYLLABLE GWEON}\N{HANGUL SYLLABLE HA}\N{HANGUL SYLLABLE NEUN} \N{HANGUL SYLLABLE AN}:",
    "again": "\N{HANGUL SYLLABLE HAN} \N{HANGUL SYLLABLE BEON} \N{HANGUL SYLLABLE DEO} "
             "\N{HANGUL SYLLABLE GO}\N{HANGUL SYLLABLE CIN}\N{HANGUL SYLLABLE DA}",
    "chosen": "\N{HANGUL SYLLABLE GO}\N{HANGUL SYLLABLE REUN} \N{HANGUL SYLLABLE AN}:",
}
# The return rules of a structure verdict, the only copy: the structure gate's refusal (gate_problem), the
# `next: structure review` line of record and `dispatch_check.py plan <area> <unit> --role structure` print these
# lines, drawn from the checks a saved return meets: copy_saved (no verdict file at the path, line 2, `full text:`),
# structure_problem (line 1, the finding lines, cause, options, pick), the new-lane check (a new lane with its
# `Verdict file:` line) and the return gate's mark check (hook_return.needs_mark). The labels come from KO_STRUCTURE.
STRUCTURE_RETURN_RULES = (
    "Structure verdict return: write no verdict file; the verdict is recorded from the saved return, and a file at "
    "the verdict path refuses the record.",
    f"Line 1 is exactly `{KO_STRUCTURE['found']}` or `{KO_STRUCTURE['none']}` (instead of `Additional instructions "
    f"received: n`) and line 2 is `H n · M n · L n`; nothing else on these two lines, no method mark.",
    f"For each counted verdict, as many lines `{KO_STRUCTURE['finding']} <key> r<round> · <finding>` as its H; the "
    f"cap on findings, the `{{severity, claim, evidence, location}}` line shape and the line 3 verdict of the "
    f"definition do not apply here; give each finding as a one-line gist so the return stays within the length "
    f"limit.",
    f"One line `{KO_STRUCTURE['cause']} <cause>`; with `{KO_STRUCTURE['found']}`, two or more lines "
    f"`{KO_STRUCTURE['option']} <n>: <option> · {KO_STRUCTURE['cost']} <cost>` with distinct option numbers <n> from "
    f"1 to 99, where neither the option nor the cost holds `{KO_STRUCTURE['again']}` or the label "
    f"`{KO_STRUCTURE['cost']}` a second time, then one line `{KO_STRUCTURE['pick']} {KO_STRUCTURE['option']} <n>` "
    f"whose <n> is one of the option numbers above; with `{KO_STRUCTURE['none']}`, one line "
    f"`{KO_STRUCTURE['pick']} <what to do>`.",
    "The order is a new Agent call under a new name with the line `Verdict file: <path>` and no `Order file:` line "
    "of the unit; record the saved return with `review record <dir> <verdict path> --from-file <saved return> "
    "--line2 '<saved line 2>'`, <dir> the current folder and <saved line 2> the saved return's line 2; when the "
    "return was sent back for length, record with `review record <dir> <verdict path> --from-file <saved full text> "
    "--line2 '<saved line 2>'`, <saved full text> the file its `full text:` line names, not the short reply.",
    "Lines from line 3 on (findings, cause, options, pick) may end with the method mark the definition asks for, "
    "and the return holds at least one.",
)


def structure_unit_problem(unit: str) -> str | None:
    """Why `dispatch_check.py plan <area> <unit> --role structure` does not take `unit`, else None: the unit's
    structure verdict file `<unit>-structure-verdict.md` is one file name in the area folder only when its key
    `<unit>-structure` is one KEY_RE takes (so no tab or line break) and the unit holds no '/'. The unit is shown
    quoted (repr), so the reason stays on one line."""
    if KEY_RE.fullmatch(unit + STRUCTURE_ENDING) and "/" not in unit:
        return None
    return (f"--role structure does not take {unit!r}: its structure verdict file is one file name in the area "
            f"folder only for a unit with no '/' whose key <unit>{STRUCTURE_ENDING} is a review key (a letter or digit "
            f"first, then letters, digits and ._:@+-, at most 200 characters)")


def structure_rules_tail(area: Path, unit: str, top: Path) -> str:
    """The end of the structure gate's refusal and of the `next: structure review` line, for the ledger of the
    repository whose toplevel is `top`: for a unit structure_unit_problem does not take, its reason and that the
    ledger key needs correcting, nothing else (no structure verdict of it can be ordered or recorded); else where the
    counted verdicts and the path come from, then STRUCTURE_RETURN_RULES. `plan --role structure` and the record read
    the ledger of the current folder's repository, so when that is not the one of `top` (another main worktree, or the
    current folder is outside git or gone) the command changes to `top` first and the record is run from there."""
    why = structure_unit_problem(unit)
    if why:
        return f". {why}; no structure verdict of {unit} can be ordered or recorded, so correct the ledger key first"
    try:
        here = Path.cwd()
        rl = load_sibling("rules_layer")
        (ours, our_main), (theirs, their_main) = rl.git_layers(here), rl.git_layers(Path(top))
        same = (ours is not None and theirs is not None
                and (our_main or ours).resolve() == (their_main or theirs).resolve())
        place = area if Path(area).is_absolute() else here / area
    except OSError:  # the current folder is gone
        same, place = False, area
    command = f"dispatch_check.py plan {shlex.quote(str(place))} {unit} --role structure"
    if same:
        return (f". The counted verdicts (key, round, H) and the verdict path come from `{command}`. "
                + " ".join(STRUCTURE_RETURN_RULES))
    return (f". The counted verdicts (key, round, H) and the verdict path come from the ledger of {top}, not the one "
            f"of the current folder: `cd {shlex.quote(str(top))} && {command}`, and record the saved return from "
            f"there too, <dir> being {top}. " + " ".join(STRUCTURE_RETURN_RULES))


# The exemption keys of the structure gate (gate_problem): the user's decision after a unit's second structure review
# on, and the user's word that opens a unit that needs a structure review.
DECISION_ENDING = "-structure-decision"
OPEN_ENDING = "-structure-open"
OK, USAGE, CONFIG, FILE_ERROR = 0, 2, 3, 5


class Stop(Exception):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_rounds_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def key_of(verdict: Path) -> str:
    numbered = NUMBERED_RE.fullmatch(Path(verdict).name)
    if numbered:
        return numbered.group(1)
    stem = Path(verdict).name
    stem = stem[:-3] if stem.endswith(".md") else stem
    return stem[:-len(VERDICT_SUFFIX)] if stem.endswith(VERDICT_SUFFIX) and len(stem) > len(VERDICT_SUFFIX) else stem


def state_location(folder: Path, home: Path | None = None) -> tuple:
    """(toplevel, `<improve_root>/state`) of the repository holding `folder`, from its main worktree. Raises
    Stop(CONFIG)."""
    rl = load_sibling("rules_layer")
    found = rl.describe_paths(folder, home, main_worktree=True)
    problem = rl.strict_problem(found, folder, "improve_root", main_worktree=True)
    if problem:
        raise Stop(CONFIG, f"paths: {problem}")
    top = Path(found["toplevel"])
    return top, top / found["values"]["improve_root"][0] / STATE_PART


def state_folder(folder: Path, home: Path | None = None) -> Path:
    """`<improve_root>/state` of the repository holding `folder` (state_location)."""
    return state_location(folder, home)[1]


def open_nofollow(path: Path, flags: int, top: Path, make_dirs: bool = False, mode: int = 0o644) -> int:
    """A file descriptor for `path`, opened from the repository toplevel `top` one folder at a time with O_NOFOLLOW, so no link below the toplevel is followed; missing folders are made with
    `make_dirs`. Raises Stop(FILE_ERROR) for a link or a non-folder on the way, FileNotFoundError for a missing
    part, and OSError for the rest."""
    path, top = Path(path), Path(top)
    try:
        parts = path.relative_to(top).parts
    except ValueError:
        raise Stop(FILE_ERROR, f"not under the repository toplevel {top}: {path}")
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise Stop(FILE_ERROR, f"not a path under the repository toplevel: {path}")
    if os.open not in os.supports_dir_fd:  # no dir_fd here (Windows, not supported by devenv): a plain open
        return os.open(path, flags, mode)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    folder = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow

    def linked(exc, at):
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):
            return Stop(FILE_ERROR, f"a link or a file where a folder belongs: {at}; the review ledgers are never "
                                    f"read or written through a link")
        return exc

    dfd = os.open(top, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        for i, part in enumerate(parts[:-1]):
            at = top.joinpath(*parts[:i + 1])
            try:
                nfd = os.open(part, folder, dir_fd=dfd)
            except FileNotFoundError:
                if not make_dirs:
                    raise
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, 0o777, dir_fd=dfd)
                try:
                    nfd = os.open(part, folder, dir_fd=dfd)
                except OSError as exc:
                    raise linked(exc, at)
            except OSError as exc:
                raise linked(exc, at)
            os.close(dfd)
            dfd = nfd
        try:
            return os.open(parts[-1], flags | nofollow | getattr(os, "O_CLOEXEC", 0), mode, dir_fd=dfd)
        except FileNotFoundError:
            raise
        except OSError as exc:
            raise linked(exc, path)
    finally:
        os.close(dfd)


def read_text(path: Path, top: Path) -> str | None:
    """The file's text, None when it (or a folder above it) is missing. Raises Stop(FILE_ERROR)."""
    try:
        fd = open_nofollow(path, os.O_RDONLY, top)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")
    try:
        with os.fdopen(fd, "r", encoding="utf-8", newline="") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")


def read_rows(path: Path, top: Path) -> list:
    """[(key, round, h, m, l, sha256, utc, copy)] with the numbers as int; [] when the file is missing.
    Raises Stop(FILE_ERROR)."""
    text = read_text(path, top)
    return [] if text is None else parse_rows(text, path)


def parse_rows(text: str, path: Path) -> list:
    rows = []
    for n, line in enumerate(text.split("\n"), 1):
        line = line[:-1] if line.endswith("\r") else line
        if not line or line.startswith("#"):
            continue
        c = line.split("\t")
        if (len(c) != 8 or not KEY_RE.fullmatch(c[0]) or not ROUND_RE.fullmatch(c[1])
                or not all(NUMBER_RE.fullmatch(x) for x in c[2:5]) or not SHA_RE.fullmatch(c[5])
                or not UTC_RE.fullmatch(c[6]) or not c[7].startswith(ARCHIVE_NAME + "/")):
            raise Stop(FILE_ERROR, f"ledger line {n} does not parse: {path} (expected key, round, H, M, L, sha256, "
                                   f"UTC time and kept copy, tab-separated)")
        rows.append((c[0], int(c[1]), int(c[2]), int(c[3]), int(c[4]), c[5], c[6], c[7]))
    return rows


def rounds_cap(user, project, cwd=None) -> tuple:
    """(cap, warnings) from `## review-rounds` of the user and project layer files for the repository holding `cwd`
    (rules_layer.rounds_cap, which `points` reads too; None: the lines for one repository are not read)."""
    return load_sibling("rules_layer").rounds_cap(user, project, cwd)


def layer_files(folder: Path, home: Path | None) -> tuple:
    """(user layer file, project layer file) for the repository holding `folder`."""
    rl = load_sibling("rules_layer")
    user, _ = rl.user_file(home)
    top, main = rl.git_layers(Path(folder).resolve())
    project, _ = rl.project_file(top, main) if top is not None else (None, [])
    return user, project


def next_step(h: int, rnd: int, cap: int) -> str:
    if h == 0:
        return "next: proceed"
    if rnd < cap:
        return f"next: fix pass, then review round {rnd + 1} of {cap}"
    if rnd == cap:
        return (f"next: the cap of {cap} round{'s' if cap != 1 else ''} is reached with H {h}; fix pass, then "
                f"confirmation round {rnd + 1}: it checks only that these findings are closed and is not counted "
                f"against the cap")
    return (f"next: the cap of {cap} round{'s' if cap != 1 else ''} is reached with H {h}; another round needs the "
            f"user's yes, recorded for round {rnd + 1} (exempt-record), else carry the open findings to the user")


def unit_state(rows: list, key: str, note: str | None = None) -> dict:
    """The structure state of `key`'s unit from the ledger rows in their recorded order; reads, never writes. `unit`:
    the key without the first of UNIT_ENDINGS it ends in. `counted`: the unit's rows (the unit, `-goal` and `-judge`
    keys) with H above 0 since its last structure verdict recorded while the state stood; such a verdict starts the
    count again and counts in `structures`, one recorded while it did not stand changes nothing. `standing`: at least
    STRUCTURE_AT counted. `needs_user`: standing again after a structure verdict. `next_verdict`: the name of the
    unit's next structure verdict file. `chosen`: no structure verdict counted yet, or `note` (the text of
    main-<unit>.md, read by the caller) holds the chosen option line of the latest one's round."""
    unit = key
    for ending in UNIT_ENDINGS:
        if key.endswith(ending) and len(key) > len(ending):
            unit = key[:-len(ending)]
            break
    structure = unit + STRUCTURE_ENDING
    counted, structures, last = [], 0, None
    for row in rows:
        if row[0] == structure:
            if len(counted) >= STRUCTURE_AT:
                structures += 1
                last = row[1]
                counted = []
        elif row[0] in (unit, unit + "-goal", unit + "-judge") and row[2] >= 1:
            counted.append(row)
    standing = len(counted) >= STRUCTURE_AT
    done = sum(1 for row in rows if row[0] == structure)
    chosen = structures == 0
    if not chosen and isinstance(note, str):
        head = f"{KO_STRUCTURE['chosen']} {unit}{STRUCTURE_ENDING} r{last} · "
        chosen = any(ln.strip().startswith(head) and ln.strip()[len(head):].strip() for ln in note.splitlines())
    return {"unit": unit, "counted": counted, "structures": structures, "standing": standing,
            "needs_user": standing and structures >= 1,
            "next_verdict": f"{unit}-structure-verdict.md" if done == 0 else f"{unit}-structure-verdict.r{done + 1}.md",
            "chosen": chosen}


def structure_problem(text: str, counted: list) -> str | None:
    """Why `text` is not a structure verdict with its five parts, else None: the first line, a finding line per H of
    each counted verdict, a common cause, two options other than fixing it once more (when a structural cause is
    found) and a pick (one of those options when found). Lines are read stripped."""
    lines = [ln.strip() for ln in text.splitlines()]
    first = lines[0] if lines else ""

    def filled(head):
        return [ln for ln in lines if ln.startswith(head) and ln[len(head):].strip()]

    if first not in (KO_STRUCTURE["found"], KO_STRUCTURE["none"]):
        return (f"the first line is not `{KO_STRUCTURE['found']}` or `{KO_STRUCTURE['none']}` (whether a structural "
                f"cause is found)")
    for r in counted:
        if len(filled(f"{KO_STRUCTURE['finding']} {r[0]} r{r[1]} · ")) < r[2]:
            return (f"fewer than {r[2]} finding lines `{KO_STRUCTURE['finding']} {r[0]} r{r[1]} · <finding>` (one per "
                    f"H of {r[0]} round {r[1]})")
    if not filled(KO_STRUCTURE["cause"] + " "):
        return f"no common cause line `{KO_STRUCTURE['cause']} <cause>`"
    numbers = set()
    if first == KO_STRUCTURE["found"]:
        shape = re.compile(re.escape(KO_STRUCTURE["option"]) + r" ([1-9][0-9]?): (.+) · "
                           + re.escape(KO_STRUCTURE["cost"]) + r" (.+)")
        for ln in lines:
            m = shape.fullmatch(ln)
            if m and KO_STRUCTURE["again"] not in m.group(2):
                numbers.add(m.group(1))
        if len(numbers) < 2:
            return (f"fewer than two structural options `{KO_STRUCTURE['option']} <n>: <option> · "
                    f"{KO_STRUCTURE['cost']} <cost>` other than `{KO_STRUCTURE['again']}`")
    picks = [ln[len(KO_STRUCTURE["pick"]) + 1:].strip() for ln in filled(KO_STRUCTURE["pick"] + " ")]
    if not picks:
        return f"no pick line `{KO_STRUCTURE['pick']} <option>`"
    if first == KO_STRUCTURE["found"]:
        heads = [f"{KO_STRUCTURE['option']} {n}" for n in numbers]
        if not any(p.startswith(h) and (len(p) == len(h) or not p[len(h)].isdigit()) for p in picks for h in heads):
            return f"the pick line does not name one of the options {sorted(numbers)}"
    return None


def gate_problem(rows: list, state: Path, top: Path, key: str, area: Path, decided, closed_passes: bool) -> str | None:
    """Why a call for `key` (a review key, or an order name) does not go ahead under the structure state of its unit,
    else None; reads, never writes. `rows` are the ledger rows, `state` the `<improve_root>/state` folder, `top` the
    project toplevel, `area` the folder of `main-<unit>.md`, and `decided(key, round)` the exemption check (None when
    it passes, else its reason). `closed_passes`: a unit with a closed marker passes (review keys only; an order name
    is judged even then). In order: a structure verdict key passes; a closed unit passes when `closed_passes`; a unit
    that needs a structure review is refused, unless the user's word opens it; after a structure verdict the chosen
    option line is asked for, and from the second structure review on the user's decision too."""
    if key.endswith(STRUCTURE_ENDING):
        return None
    unit = unit_state(rows, key)["unit"]
    if closed_passes and (state / "dispatch-seal" / f"{unit}.closed").exists():
        return None
    try:
        note = (area / f"main-{unit}.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        note = None
    st = unit_state(rows, key, note)
    if st["standing"]:
        # The user's word opens it (`user-open:` in `## review-rounds` of the project layer only, on by default). The
        # project layer file is the main worktree's, whoever calls: on when it is missing or no line of it names
        # user-open (any case, `-` or `_`), else only when that is one line read as `user-open: on` in
        # `## review-rounds` of a devenv.local.md; any other spelling, a second line, the older file name or an
        # unreadable file turns it off.
        rl = load_sibling("rules_layer")
        here, main_tree = rl.git_layers(Path(top).resolve())
        project = rl.project_file(main_tree or here)[0] if here is not None else None
        opens, many = True, 0
        if project is not None:
            try:
                named = [ln for ln in rl.devenv_state().regular_text(project).splitlines()
                         if re.search(r"user[-_]open", ln, re.IGNORECASE)]
                many = len(named) if len(named) > 1 else 0  # u2b G2: the refusal says this is why it is off
                opens = not named or (len(named) == 1 and Path(project).name == rl.NEW_NAME and [
                    raw for name, raw, _ in rl.section_lines(project, SECTION) if name == "user-open"] == ["on"])
            except (OSError, UnicodeDecodeError):
                opens = False
        n = sum(1 for r in rows if r[0] in (unit, unit + "-goal", unit + "-judge") and r[2] >= 1)
        if opens and any(decided(f"{unit}{OPEN_ENDING}", t) is None for t in (n, n - 1, n - 2)):
            return None
        why = (f"{unit} needs a structure review: {len(st['counted'])} verdicts with H above 0 since its last "
               f"structure review, so no order, fix, review round or exemption of {unit} goes ahead. Dispatch one "
               f"review lane with the line `Verdict file: {area / st['next_verdict']}` and no `Order file:` line of "
               f"{unit}; the lane returns the structure verdict without writing it, and it is recorded from its saved "
               f"return with `review record --from-file`; the prompt also says: the first line is exactly "
               f"{KO_STRUCTURE['found']} or {KO_STRUCTURE['none']} instead of Additional instructions received, write "
               f"no verdict file, and return the whole structure verdict")
        if st["needs_user"]:
            why += (f". This is structure review {st['structures'] + 1} of {unit}: it clears only with the user's "
                    f"decision recorded as well")
        if opens:
            why += (f". Only when the user has said to go on with {unit} without a structure review: confirm it in a "
                    f"question dialog (AskUserQuestion) whose question names `{unit}{OPEN_ENDING}` and `round {n}`, "
                    f"first option labeled exactly `Run round {n} once`; only on that answer run `<python> "
                    f"~/.claude/scripts/devenv_engine.py exempt-record {shlex.quote(str(top))} --key "
                    f"{unit}{OPEN_ENDING} --round {n} --quote \"Run round {n} once\" --session <session id> "
                    f"--require-key-in-question`, then call again; never offer it on your own")
        elif many:
            why += (f". The user's word does not open {unit} here: {project} has {many} lines naming user-open, and "
                    f"that way is on only with one line `user-open: on` in `## {SECTION}` of a devenv.local.md "
                    f"(or none)")
        return why + structure_rules_tail(area, unit, top)
    if not st["chosen"]:
        # the round `chosen` is matched against (unit_state's count again, unchanged): the ledger round of the latest
        # structure verdict recorded while the state stood, not the number of such verdicts
        last, run = None, 0
        for row in rows:
            if row[0] == unit + STRUCTURE_ENDING:
                if run >= STRUCTURE_AT:
                    last, run = row[1], 0
            elif row[0] in (unit, unit + "-goal", unit + "-judge") and row[2] >= 1:
                run += 1
        return (f"{unit} has structure verdict r{last} recorded, and {area / ('main-' + unit + '.md')} "
                f"holds no line `{KO_STRUCTURE['chosen']} {unit}{STRUCTURE_ENDING} r{last} · <option> · "
                f"<reason>`; write the chosen option and its reason there, then call again")
    s = st["structures"]
    if s >= 2:
        why = decided(f"{unit}{DECISION_ENDING}", s)
        if why is not None:
            return (f"{unit} has stood for a structure review {s} times, so it goes on only with the user's "
                    f"decision: ask the user in a question dialog (AskUserQuestion) whose question names "
                    f"`{unit}{DECISION_ENDING}` and `round {s}`, first option labeled exactly `Run round {s} once`; "
                    f"only on that answer run `<python> ~/.claude/scripts/devenv_engine.py exempt-record "
                    f"{shlex.quote(str(top))} --key {unit}{DECISION_ENDING} --round {s} --quote \"Run round {s} "
                    f"once\" --session <session id> --require-key-in-question`, then call again (the exempt check "
                    f"says: {why})")
    return None


def make_verdict(path: Path, data: bytes) -> None:
    """Writes a verdict file that is not there yet (never through a link, never over a file). Raises Stop."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    except FileExistsError:
        raise Stop(USAGE, f"the verdict file {path} appeared while the runner's answer was checked; record again "
                          f"(nothing recorded)")
    except OSError as exc:
        raise Stop(FILE_ERROR, f"verdict file not written: {path} ({type(exc).__name__}) (nothing recorded)")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def read_verdict(path: Path) -> tuple:
    """(bytes, h, m, l). Raises Stop(USAGE)."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise Stop(USAGE, f"verdict unreadable: {path} ({type(exc).__name__})")
    return verdict_counts(data, path)


def verdict_counts(data: bytes, path: Path) -> tuple:
    """(data, h, m, l) from the second line. Raises Stop(USAGE)."""
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise Stop(USAGE, f"verdict unreadable: {path} ({type(exc).__name__})")
    m = COUNT_RE.fullmatch(lines[1].strip()) if len(lines) >= 2 else None
    if m is None:
        raise Stop(USAGE, f"the verdict's second line is not `H <n> · M <n> · L <n>`: {path}")
    counts = tuple(int(m.group(i)) for i in (1, 2, 3))
    if max(counts) > COUNT_MAX:
        raise Stop(USAGE, f"a count on the verdict's second line is above {COUNT_MAX}, more than the ledger holds: "
                          f"{path}")
    return (data,) + counts


def evidence_lines(text: str) -> tuple:
    """(H lines, H lines without an evidence field) of the verdict `text`: the 0-based indexes, from line 3 on, of each
    line in the shape the definitions ask for (H_LINE) that is the whole finding (the next line is none, blank, a `#`
    heading or NEXT_HEAD), and of those, each that holds neither `regress:` nor `quote:` nor both `class:` and
    `origin:` (EVIDENCE_RE) in that line. The one reader of that shape: hook_return.py's return gate loads it from
    here."""
    found, bare = [], []
    lines = text.splitlines()
    for i, line in enumerate(lines[2:], 2):
        after = lines[i + 1] if i + 1 < len(lines) else ""
        if H_LINE.match(line) and (not after.strip() or after.startswith("#") or NEXT_HEAD.match(after)):
            found.append(i)
            fields = {m.group(1) for m in EVIDENCE_RE.finditer(line)}
            if not ({"regress", "quote"} & fields or {"class", "origin"} <= fields):
                bare.append(i)
    return found, bare


def shown_lines(numbers: list) -> str:
    """`line <n>` (1-based) of at most LINES_SHOWN of the 0-based `numbers`, and how many more."""
    more = len(numbers) - LINES_SHOWN
    return ", ".join(f"line {i + 1}" for i in numbers[:LINES_SHOWN]) + (f" and {more} more" if more > 0 else "")


def copy_name(key: str, rnd: int) -> str:
    """The kept copy's path under the state folder: a fixed-length hash of the key, so any key fits a file name and
    keys that differ only in case do not meet on a file system that ignores case."""
    return f"{ARCHIVE_NAME}/{hashlib.sha256(key.encode('utf-8')).hexdigest()[:COPY_HASH]}-r{rnd}.md"


def keep_copy(target: Path, data: bytes, top: Path) -> None:
    """Writes the round's copy once; an existing copy with the same bytes stays, other bytes are an error."""
    try:
        fd = open_nofollow(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, top, make_dirs=True)
    except FileExistsError:
        try:
            with os.fdopen(open_nofollow(target, os.O_RDONLY, top), "rb") as fh:
                same = fh.read() == data
        except OSError as exc:
            raise Stop(FILE_ERROR, f"kept copy unreadable: {target} ({type(exc).__name__})")
        if not same:
            raise Stop(FILE_ERROR, f"a kept copy with other bytes is already there: {target}; it is never "
                                   f"overwritten")
        return
    except OSError as exc:
        raise Stop(FILE_ERROR, f"kept copy not written: {target} ({type(exc).__name__})")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


@contextlib.contextmanager
def locked_ledger(state: Path, top: Path):
    """The ledger opened for appending (made when missing) and locked, with its rows: (file, rows). Every writer of
    the ledger or of the running rounds holds this lock. Raises Stop(FILE_ERROR)."""
    ledger = state / LEDGER_NAME
    try:
        fd = open_nofollow(ledger, os.O_RDWR | os.O_CREAT | os.O_APPEND, top, make_dirs=True)
    except OSError as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {ledger} ({type(exc).__name__})")
    with os.fdopen(fd, "a+", encoding="utf-8", newline="\n") as fh:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)  # two writers at once: the second sees the first one's rows
        except ImportError:  # no lock on Windows (not supported by devenv)
            pass
        fh.seek(0)
        try:
            text = fh.read()
        except UnicodeDecodeError as exc:
            raise Stop(FILE_ERROR, f"ledger unreadable: {ledger} ({type(exc).__name__})")
        yield fh, parse_rows(text, ledger)


def read_running(state: Path, top: Path) -> list:
    """[(key, round, verdict path, sha256 or -, session, epoch)] of the running rounds file; [] when missing.
    Raises Stop(FILE_ERROR) for a line that does not parse."""
    path = state / RUNNING_NAME
    text = read_text(path, top)
    rows = []
    for n, line in enumerate((text or "").split("\n"), 1):
        if not line or line.startswith("#"):
            continue
        c = line.split("\t")
        if (len(c) != 6 or not KEY_RE.fullmatch(c[0]) or not ROUND_RE.fullmatch(c[1]) or not c[2]
                or not (c[3] == "-" or SHA_RE.fullmatch(c[3])) or not re.fullmatch(r"[0-9]{1,12}", c[5])):
            raise Stop(FILE_ERROR, f"running rounds line {n} does not parse: {path}")
        rows.append((c[0], int(c[1]), c[2], c[3], c[4], int(c[5])))
    return rows


def file_digest(path: Path) -> str:
    """The sha256 of a verdict file's bytes, `-` when there is none."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return "-"


def call_ref(data: dict) -> str:
    """What a reservation's session cell holds after the session: ` <tool_use id> <record>`, `record` being the session
    record that gets the call's result (a subagent's own record for its call), or "" when the hook's input `data` does
    not name them."""
    call, record, agent = data.get("tool_use_id"), data.get("transcript_path"), data.get("agent_id")
    if not (isinstance(call, str) and CALL_RE.fullmatch(call) and isinstance(record, str) and record.isprintable()
            and os.path.isabs(record) and record.endswith(".jsonl")):
        return ""
    if agent:
        if not (isinstance(agent, str) and CALL_RE.fullmatch(agent)):
            return ""
        record = f"{record[:-len('.jsonl')]}/subagents/agent-{agent}.jsonl"
    return f" {call} {record}"


def never_started(reserved: tuple) -> bool:
    """True when the session record shows that the call of this reservation (call_ref) ended in an error (another hook,
    the user or Claude Code refused it, or the session ended first) and no lane of it exists: no lane's meta file holds
    the call's id, and no file of a lane with the call's name was written since the reservation (a named lane's meta
    file does not hold the id). A named call whose result is marked `interrupted` (the session ended first) is False
    without such a file too: a lane in a split pane leaves none there. Only `user` and `assistant` lines count: other
    lines hold copies. Anything missing or unreadable is False: the reservation holds."""
    cells = reserved[4].split(" ", 2)
    if len(cells) != 3:
        return False
    call, record = cells[1], Path(cells[2])
    try:
        ds = load_sibling("devenv_state")
        used, name, errors, cut_off = False, None, [], False
        with ds.regular_open(record) as fh:
            for line in fh:
                if call.encode() not in line:
                    continue
                entry = json.loads(line)
                content = entry["message"]["content"] if entry["type"] in ("user", "assistant") else None
                for block in content if isinstance(content, list) else []:
                    if block.get("type") == "tool_use" and block.get("id") == call:
                        used, name = True, block["input"].get("name")
                    elif block.get("type") == "tool_result" and block.get("tool_use_id") == call:
                        errors.append(block.get("is_error") is True)
                        cut_off = cut_off or entry.get("toolDenialKind") == "interrupted"
        if not (used and errors and all(errors)) or (name and cut_off):
            return False
        lanes = record.parent if record.parent.name == "subagents" else record.with_suffix("") / "subagents"
        try:
            files = os.listdir(lanes)
        except FileNotFoundError:  # no lane of this session ever started
            files = []
        named = re.compile(rf"agent-a{re.escape(name.strip())}-[0-9a-f]{{16}}\..+") if name else None
        for file in files:
            if file.endswith(".meta.json") and call.encode() in ds.regular_bytes(lanes / file):
                return False
            if named and named.fullmatch(file) and os.stat(lanes / file).st_mtime >= reserved[5]:
                return False
        return True
    except Exception:  # what cannot be read proves nothing
        return False


def live_running(running: list, rows: list, now: float, cap: int) -> list:
    """[(reservation, written)] of the reservations that still hold, `written` when its verdict file changed since it
    was made. A reservation ends when its key's recorded rounds reach its round. A written one, or one past `cap`,
    holds until then; one within the cap whose verdict file is unchanged also ends RESERVE_SECONDS after it was made.
    A verdict file that cannot be read counts as unchanged."""
    live = []
    for r in running:
        if sum(1 for row in rows if row[0] == r[0]) >= r[1]:
            continue
        try:
            written = file_digest(Path(r[2])) != r[3]
        except OSError:
            written = False
        if not written and r[1] <= cap and not 0 <= now - r[5] < RESERVE_SECONDS:
            continue
        live.append((r, written))
    return live


def write_running(state: Path, top: Path, running: list) -> None:
    """Replaces the running rounds file (called under locked_ledger). Raises Stop(FILE_ERROR)."""
    path = state / RUNNING_NAME
    try:
        fd = open_nofollow(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, top, make_dirs=True)
    except OSError as exc:
        raise Stop(FILE_ERROR, f"running rounds not written: {path} ({type(exc).__name__})")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(RUNNING_HEADER + "".join("\t".join(str(x) for x in r) + "\n" for r in running))


def entry_names(real: Path) -> list:
    """The names of the entries in `real`'s folder that are `real` (os.stat: the same st_dev and st_ino), sorted, or
    [real.name] when none is found: on a volume that ignores case the letters the caller typed can differ from the
    entry's. Raises Stop(USAGE) when `real` or its folder cannot be read."""
    try:
        mine = os.stat(real)
        entries = list(os.scandir(real.parent))
    except OSError as exc:
        raise Stop(USAGE, f"cannot list the folder of --from-file: {real.parent} ({type(exc).__name__}); nothing "
                          f"copied; record without --from-file")
    names = []
    for entry in entries:
        try:
            seen = os.stat(entry.path)
        except (OSError, ValueError):
            continue
        if (seen.st_dev, seen.st_ino) == (mine.st_dev, mine.st_ino):
            names.append(entry.name)
    return sorted(names) or [real.name]


def earlier_larger(real: Path, parts, size: int, line2: str):
    """The path of an earlier saved return that refuses `real`, else None: in `real`'s own folder, a name of the same
    agent with a lower number (either name), a regular file by lstat and opened with O_NOFOLLOW (a link, FIFO or
    folder is never opened) of more than `size` bytes and at most READ_MAX, whose second line, read as UTF-8 with surrogatepass (as the
    gate saves), equals `line2`. A candidate that cannot be read or decoded is skipped. Raises Stop(USAGE) when the
    folder cannot be listed."""
    ds = load_sibling("devenv_state")
    try:
        entries = sorted(os.scandir(real.parent), key=lambda e: e.name)
    except OSError as exc:
        raise Stop(USAGE, f"cannot list the folder of --from-file: {real.parent} ({type(exc).__name__}); nothing "
                          f"copied; record without --from-file")
    for entry in entries:
        found = SAVED_PARTS.fullmatch(entry.name)
        if found is None or found.group("agent") != parts.group("agent"):
            continue
        if int(found.group("n")) >= int(parts.group("n")):
            continue
        try:
            seen = os.lstat(entry.path)
            if not stat.S_ISREG(seen.st_mode):
                continue
            if seen.st_size <= size:
                continue
            if seen.st_size > READ_MAX:
                continue
            with os.fdopen(ds.regular_fd(entry.path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as fh:
                data = fh.read(READ_MAX)  # bounded even when the file grew after the lstat
        except OSError:
            continue
        try:
            lines = data.decode("utf-8", "surrogatepass").splitlines()
        except UnicodeDecodeError:
            continue
        if len(lines) >= 2 and lines[1].strip() == line2.strip():
            return Path(entry.path)
    return None


def take_back(verdict: str, ident: tuple) -> str | None:
    """Removes the verdict file `verdict` when it is still the file this call made (its (st_dev, st_ino) is `ident`);
    None when it is gone, else why not (the error's type name, or ChangedFile). Never removes another file. The
    lstat and the unlink are two steps: a writer that replaces the file between them is not stopped (ceiling; a
    lock every writer of a verdict file takes is the way past it)."""
    try:
        now = os.lstat(verdict)
        if not stat.S_ISREG(now.st_mode) or (now.st_dev, now.st_ino) != ident:
            return "ChangedFile"
        os.unlink(verdict)
        return None
    except OSError as exc:
        return type(exc).__name__


def copy_saved(args, verdict: Path, check=None, made: list | None = None) -> tuple:
    """Copies the saved return `args.from_file` into `verdict` (see the docstring) and returns (data, h, m, l).
    Raises Stop(USAGE) before writing anything when a check fails. `check` (a structure verdict's check: text to a
    reason or None) runs before the verdict file is written, and an earlier larger saved return that fails it does not
    refuse this one. `made` (a structure verdict's record) gets the new file's (st_dev, st_ino); a copy that cannot be
    written whole is then removed here."""
    ds = load_sibling("devenv_state")
    base = (Path(args.home) / ".claude" / "state" if args.home is not None else ds.default_root()) / RETURNS_PART
    try:
        real = Path(args.from_file).expanduser().resolve(strict=True)
        allowed = base.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise Stop(USAGE, f"--from-file is not a saved return under {base}: {args.from_file} ({type(exc).__name__})")
    if allowed not in real.parents:
        raise Stop(USAGE, f"--from-file is not under {base}: {args.from_file}")
    try:
        data = ds.regular_bytes(real)  # a FIFO, folder or device raises before it is opened
    except OSError as exc:
        raise Stop(USAGE, f"--from-file is not a regular file: {args.from_file} ({type(exc).__name__})")
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise Stop(USAGE, f"--from-file unreadable: {args.from_file} ({type(exc).__name__})")
    short = next((ln.strip() for ln in lines if ln.strip().startswith("full text:")), None)
    if short is not None:
        raise Stop(USAGE, f"--from-file is a short return sent after a send-back; its line `{short}` names the saved "
                          f"full text: record that file (nothing copied)")
    if len(lines) < 2 or lines[1].strip() != args.line2.strip():
        raise Stop(USAGE, f"--line2 is not the second line of {args.from_file}; pick the saved return of this round "
                          f"(nothing copied)")
    named = [p for p in (SAVED_PARTS.fullmatch(n) for n in entry_names(real)) if p is not None]
    if any(p.group("rewrite") for p in named):
        raise Stop(USAGE, f"--from-file is the reply saved right after a send-back (a rewrite name): {args.from_file}; "
                          f"pick the earlier `<agent id>-<n>.md` full text of the same agent in the same session "
                          f"folder, or record without --from-file when no full text was saved (nothing copied)")
    for parts in named:
        earlier = earlier_larger(real, parts, len(data), args.line2)
        if earlier is not None and check is not None:
            try:
                rejected = check(ds.regular_bytes(earlier).decode("utf-8")) is not None
            except (OSError, UnicodeDecodeError):
                rejected = True
            if rejected:  # an earlier save that can never be recorded does not refuse this one
                continue
        if earlier is not None:
            raise Stop(USAGE, f"--from-file is smaller than the earlier saved return {earlier} of the same agent with "
                              f"the same second line; pick that file, or record without --from-file (nothing copied)")
    counts = verdict_counts(data, real)
    if check is not None:
        problem = check(data.decode("utf-8"))
        if problem is not None:
            raise Stop(USAGE, f"--from-file is not a structure verdict with its five parts: {problem}; nothing copied. "
                              f"When the same lane returns again, record that saved return with --from-file")
    try:
        os.lstat(verdict)
        if check is not None:  # a structure verdict: it is never recorded without --from-file, so the file must go
            raise Stop(USAGE, f"the verdict file is already there: {verdict}; --from-file never overwrites it. An "
                              f"earlier call may have copied it and then failed before its ledger row was written. "
                              f"Only when `review status` shows no row of its key with this file's bytes (compare the "
                              f"row's `sha256` in that output with the first 12 hex digits of `shasum -a 256 "
                              f"{verdict}`; then it is only a copy of the saved return with no ledger row): fix what "
                              f"that call reported, "
                              f"remove {verdict}, then run the same record command again with the same "
                              f"--from-file and --line2. When such a row exists the verdict is already recorded: do "
                              f"not remove the file")
        raise Stop(USAGE, f"the verdict file is already there: {verdict}; --from-file never overwrites it. An earlier "
                          f"call may have copied it and then failed; record it without --from-file")
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise Stop(USAGE, f"verdict place unreadable: {verdict} ({type(exc).__name__})")
    try:
        fd = ds.regular_fd(str(verdict), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise Stop(USAGE, f"verdict not written: {verdict} ({type(exc).__name__})")
    made_at = os.fstat(fd)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except OSError as exc:
        if made is None:  # not a structure verdict: as it was
            raise
        taken = ("the half-written copy was removed" if take_back(str(verdict), (made_at.st_dev, made_at.st_ino)) is None
                 else f"the half-written copy {verdict} is left: remove it first")
        raise Stop(USAGE, f"verdict not written: {verdict} ({type(exc).__name__}); {taken}")
    if made is not None:
        made.append((made_at.st_dev, made_at.st_ino))
    return counts


def new_lane_problem(args, key: str, state: Path, top: Path, home: Path) -> str | None:
    """The refusal reason when the saved return `args.from_file` of structure key `key` is not from a lane first started
    for this verdict file after the unit's last verdict, else None; reads, never writes. The record (record) has
    checked K, that `key` is the verdict file's own key. The agent id `a<name>-<16 hex digits>` (AGENT_ID_RE) is read
    from the saved return's entry names (entry_names); none, or more than one, refuses. S is the id's first start: the
    earliest of its lines in the SubagentStart markers of every session, `<home>/.claude/state/lanes/started/*`
    (lane_ledger.marker_file, each read with lane_ledger.read_markers); a folder that cannot be listed, no line of the
    id, a line of any session that does not parse, or a time that cannot be read refuses.
    N: S is later than the second of the newest ledger row of the unit's keys `<unit>`, `<unit>-goal` and
    `<unit>-judge` (no row: passes; a row time that cannot be read refuses). D: of the lines of the id's name in the
    lane record `<state>/lane-units.tsv` (hook_agent.LANES_NAME; a line that is not UTF-8 is skipped, one of the name
    whose time cannot be read refuses), the newest at or before S is a record line with a `verdict=` cell that names
    the verdict file once both paths are resolved, and that cell's key is the verdict file's own structure key. A
    --from-file that does not resolve gives None (copy_saved refuses it). Raises Stop(USAGE) when its folder cannot be
    listed, and Stop(FILE_ERROR) when a marker, the marker folders `lanes` and `started`, or the lane record is a link,
    or a marker or the lane record is not a regular file or unreadable."""
    try:
        real = Path(args.from_file).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    mine = Path(args.verdict).resolve(strict=False)
    redo = (f"; dispatch a new review lane under a new name with the line `Verdict file: {mine}` and record its saved "
            f"return (nothing recorded)")
    agents = sorted({p.group("agent") for p in map(SAVED_PARTS.fullmatch, entry_names(real)) if p is not None})
    ident = AGENT_ID_RE.fullmatch(agents[0]) if len(agents) == 1 else None
    if ident is None:
        return (f"not a new lane (N check): the saved return's name holds no single agent id `a<name>-<16 hex "
                f"digits>` ({', '.join(agents) or real.name}), so its first start is not known" + redo)
    agent, name = agents[0], ident.group(1)
    utc = "%Y-%m-%dT%H:%M:%SZ"
    # S: the id's earliest start in the SubagentStart markers of every session (a lane woken in a later session has
    # a later first line there)
    ll = load_sibling("lane_ledger")
    root = Path(home) / ".claude" / "state"
    folder = ll.marker_file(root, "x").parent
    unknown = f"not a new lane (N check): the first start of {agent} cannot be read from {folder}"
    for part in (folder.parent, folder):
        try:
            if stat.S_ISLNK(os.lstat(part).st_mode):
                raise Stop(FILE_ERROR, f"start marker folder is a link: {part}; it is never read through a link")
        except FileNotFoundError:
            return f"{unknown} (no marker)" + redo
        except OSError as exc:
            return f"{unknown} ({type(exc).__name__})" + redo
    try:
        sessions = sorted(e.name for e in os.scandir(folder))
    except OSError as exc:
        return f"{unknown} (the folder cannot be listed: {type(exc).__name__})" + redo
    starts, broken = [], False
    for sid in sessions:
        marker = ll.marker_file(root, sid)
        try:
            linked = stat.S_ISLNK(os.lstat(marker).st_mode)
        except OSError as exc:
            raise Stop(FILE_ERROR, f"start marker unreadable: {marker} ({type(exc).__name__})")
        if linked:
            raise Stop(FILE_ERROR, f"start marker is a link: {marker}; it is never read through a link")
        errors = []
        found = ll.read_markers(root, sid, errors).get(agent)
        unread = [e for e in errors if not e.startswith("line ")]
        if unread:
            raise Stop(FILE_ERROR, f"start marker unreadable: {marker} ({unread[0]})")
        broken = broken or bool(errors)  # a line that does not parse may be the id's earliest
        if found is not None:
            starts.append(found)
    s = min(starts) if starts else None
    try:
        if broken or s is None or not math.isfinite(s):
            raise ValueError
        started = time.strftime(utc, time.gmtime(s))
    except (OverflowError, ValueError, OSError):
        return f"{unknown} (none of it, or a line that does not parse)" + redo
    # N: first started after the second of the unit's newest verdict row (the row time holds whole seconds)
    unit = unit_state([], key)["unit"]
    for r in read_rows(state / LEDGER_NAME, top):
        if r[0] in (unit, unit + "-goal", unit + "-judge"):
            try:
                at = calendar.timegm(time.strptime(r[6], utc))
            except ValueError:
                at = None
            if at is None or math.floor(s) <= at:
                return (f"not a new lane (N check): {agent} first started at {started}, not after {r[0]} round {r[1]} "
                        f"of {unit} recorded at {r[6]}" + redo + (LANE_HELD if at is not None else ""))
    # D: the newest line of the name at or before S names this verdict file
    lanes = state / load_sibling("hook_agent").LANES_NAME
    chosen = None
    try:
        fd = open_nofollow(lanes, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0), top)
    except FileNotFoundError:
        fd = None
    except OSError as exc:
        raise Stop(FILE_ERROR, f"lane record unreadable: {lanes} ({type(exc).__name__})")
    if fd is not None:
        try:
            with os.fdopen(fd, "rb") as fh:
                if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                    raise Stop(FILE_ERROR, f"lane record unreadable: {lanes} (not a regular file)")
                raw_lines = fh.read().split(b"\n")
        except OSError as exc:
            raise Stop(FILE_ERROR, f"lane record unreadable: {lanes} ({type(exc).__name__})")
        for raw in raw_lines:
            try:
                cells = raw.decode("utf-8").split("\t")
            except UnicodeDecodeError:
                continue  # that line only
            if cells[0] != name:
                continue
            try:
                at = calendar.timegm(time.strptime(cells[1], utc)) if len(cells) >= 2 and UTC_RE.fullmatch(cells[1]) \
                    else None
            except ValueError:
                at = None
            if at is None:  # whether it is at or before S is not known
                return (f"not a new lane (D check): a line of lane {name} in {lanes} has no time that can be read"
                        + redo)
            if at <= s:
                chosen = cells
    parts = [c.partition("=") for c in chosen[2:]] if chosen is not None else []
    own = key_of(Path(args.verdict))
    shaped = all(sep and kind in ("order", "verdict") and Path(value).is_absolute() for kind, sep, value in parts)
    if chosen is None or not shaped or not any(kind == "verdict" and Path(value).resolve(strict=False) == mine
                                               and key_of(Path(value)) == own for kind, _, value in parts):
        return (f"not a new lane (D check): the newest line of lane {name} in {lanes} at or before its first start "
                f"{started} does not name {mine} as the structure verdict it was started for" + redo)
    return None


def outside_judge_problem(args, key: str, lane: str, taken: list | None, state: Path, top: Path) -> str | None:
    """The refusal reason for a second-judgment verdict of a project whose lane is the outside review tool, else None
    with (the runner's answer bytes, whether the verdict file is still to be made) added to `taken`. The verdict file
    `<name>-judge-verdict.md` (round N: `<name>-judge-verdict.r<N>.md`) maps to the runner's name `<name>-judge`
    (`<name>-judge-r<N>`), which must be of the runner's form (cross_verify_run.NAME_RE). A verdict file whose bytes
    already have a row of the key passes (record answers `already recorded`). Otherwise its round (no `.r`: 1) must be
    the key's recorded rounds plus one, and the round must pass what the Agent gate judges before a judge lane's round
    (gate_problem, then hook_agent.cap_problem with the user's exemption). In the runner's area XV_AREA beside the
    verdict file, the runner's ledger of that name (the one trust anchor; the evidence guard keeps every session from
    writing it) must hold exactly one completed stage XV_STAGE attempt-end line, and the verdict file's bytes must hash
    to its answer_sha256 (the runner hashes the whole answer file, its end line included, and writes its output with
    the same bytes). A verdict file that is not there yet is to be made from the runner's stage output in that area,
    whose bytes pass the same hash check. A refusal at the cap prints the cap's warnings first. Reads, never writes."""
    xv = load_sibling("cross_verify_run")
    verdict = Path(args.verdict)
    lead = f"{key} is a second judgment of a project whose second-judgment lane is {lane}, the outside review tool: "
    if args.from_file is not None:
        return lead + ("its verdict is the cross-verify runner's stage 1 answer, never a saved lane return; record it "
                       "without --from-file and --line2 (nothing recorded)")
    named = re.fullmatch(r"(.+)-verdict(?:\.r([1-9][0-9]*))?\.md", verdict.name)
    if named is None or named.group(1) != key:
        return lead + (f"its verdict file is named `<name>-judge-verdict.md` (round N: `<name>-judge-verdict.r<N>.md`), "
                       f"which maps to the runner's name `<name>-judge` (`<name>-judge-r<N>`); {verdict.name} is not "
                       f"(nothing recorded)")
    stem = key + (f"-r{named.group(2)}" if named.group(2) else "")
    if not xv.NAME_RE.fullmatch(stem):
        return lead + (f"the runner takes only a name of the form {xv.NAME_RE.pattern} (lowercase letters, digits and "
                       f"hyphens), and this verdict maps to {stem}; name the unit in that form (nothing recorded)")
    rows = [r for r in read_rows(state / LEDGER_NAME, top) if r[0] == key]
    make = not os.path.lexists(verdict)
    if not make:
        try:
            again = hashlib.sha256(verdict.read_bytes()).hexdigest() in {r[5] for r in rows}
        except OSError as exc:
            return lead + f"{verdict} cannot be read ({type(exc).__name__}) (nothing recorded)"
        if again:  # the same bytes recorded again: record answers `already recorded` as for any key
            return outside_take(verdict, taken)
    rnd = int(named.group(2) or 1)
    if rnd != len(rows) + 1:
        return lead + (f"{verdict.name} is round {rnd}, but {key} has {len(rows)} recorded round"
                       f"{'s' if len(rows) != 1 else ''}, so the next verdict file is round {len(rows) + 1} "
                       f"({key}-verdict{'' if not rows else f'.r{len(rows) + 1}'}.md); a round is never skipped "
                       f"(nothing recorded)")
    # the judgment the Agent gate makes before a judge lane's round (hook_agent.round_problem): the structure gate, then
    # the cap with the user's exemption for a round past it, by the same functions
    ha = load_sibling("hook_agent")
    why = gate_problem(read_rows(state / LEDGER_NAME, top), state, top, key, verdict.parent,
                       lambda k, r: ha.exempt_problem(top, k, r), True)
    if not why:
        user, project = layer_files(Path(args.dir), args.home)
        cap, warns = rounds_cap(user, project, Path(args.dir))
        why = ha.cap_problem(rows, cap, top, key, "-")
        for w in warns if why else ():  # a round that passes shows them once, in record_steps
            print(w, file=sys.stderr)
    if why:
        return lead + f"round {rnd} is judged as the Agent gate judges a judge lane's round: {why} (nothing recorded)"
    area = verdict.parent / XV_AREA
    ledger = xv.ledger_file(area, stem)
    output = area / f"{stem}-xv-{xv.OUTPUT_PARTS[XV_STAGE]}.md"
    run = (f"run stage {XV_STAGE} of the cross-verify runner (cross_verify_run.py) with --area {area} --name {stem}, "
           f"then record again (nothing recorded)")
    if ledger.is_symlink() or not ledger.is_file():
        return lead + f"the runner's ledger {ledger} is not there as a regular file; {run}"
    try:
        records = xv.ledger_read(area, stem)
    except xv.LedgerError as exc:
        return lead + f"the runner's ledger cannot be read ({exc}); {run}"
    ends = [r for r in records if r.get("kind") == "attempt-end" and r.get("stage") == f"S{XV_STAGE}"
            and r.get("lane") == xv.TOOL and r.get("outcome") == "completed"]
    if len(ends) > 1:
        return lead + (f"the runner's ledger {ledger} holds {len(ends)} completed stage {XV_STAGE} answers; one name "
                       f"has one completed answer, so none of them is recorded. Show this to the user (nothing "
                       f"recorded)")
    digest = ends[0].get("answer_sha256") if ends else None
    if not (isinstance(digest, str) and SHA_RE.fullmatch(digest)):
        return lead + f"the runner's ledger {ledger} holds no completed stage {XV_STAGE} attempt-end line; {run}"
    source = output if make else verdict  # a verdict file not there yet is made from the runner's output
    if make and (output.is_symlink() or not output.is_file()):
        return lead + (f"neither the verdict file nor the runner's stage {XV_STAGE} output {output} is there as a "
                       f"regular file; {run}")
    try:
        data = source.read_bytes()
    except OSError as exc:
        return lead + f"{source} cannot be read ({type(exc).__name__}) (nothing recorded)"
    if hashlib.sha256(data).hexdigest() != digest:
        return lead + (f"the sha256 of {source.name} is not the answer_sha256 of the completed stage {XV_STAGE} "
                       f"line of the runner's ledger {ledger.name}: the text is not the runner's answer as it gave "
                       f"it, so it is not recorded. Remove a changed verdict file and record again (record copies the "
                       f"runner's output when that output is unchanged), or {run}")
    if taken is not None:
        taken.append((data, make))
    return None


def outside_take(verdict: Path, taken: list | None) -> None:
    """outside_judge_problem's pass for a verdict file whose bytes already have a row of its key: `taken` gets them,
    so record answers `already recorded` as it does for any key."""
    if taken is not None:
        taken.append((verdict.read_bytes(), False))
    return None


def judge_round_problem(args, key: str, state: Path, top: Path, taken: list | None = None) -> str | None:
    """The refusal reason when round 1 of a second-judgment key (JUDGE_SUFFIX, case ignored; the key recorded or the
    verdict file's own key) has no reservation of the Agent gate where that gate is on, else None. Where the project's
    second-judgment lane (rules_layer.second_judgment_here for the record's folder) is the outside review tool, every
    round of such a key is judged by outside_judge_problem instead, before the later-round and the gate-off passes,
    and `taken` gets the runner's answer; a lane that cannot be read is the reservation rule, a read that fails is a
    refusal. Reads, never writes. Raises Stop(FILE_ERROR) for a ledger or running rounds file that cannot be read."""
    own = key_of(Path(args.verdict))
    if not any(k.casefold().endswith(JUDGE_SUFFIX) for k in (key, own)):
        return None
    if own.casefold().endswith(JUDGE_SUFFIX) and key != own:
        return (f"the verdict file {Path(args.verdict).name} is a second-judgment verdict (its key {own} ends in "
                f"`-judge`) and is recorded under that key only: --key {key} is refused. Record it without --key.")
    try:
        rl = load_sibling("rules_layer")
        lane = rl.second_judgment_here(Path(args.dir), args.home)[0]
    except Exception as exc:  # fail-closed: whether the outside tool's check applies is not known
        return (f"the second-judgment lane of {args.dir} could not be read ({type(exc).__name__}), so no round of "
                f"second-judgment key {key} is recorded; run `second-judgment` for that folder and show its answer "
                f"to the user")
    if lane == rl.SECOND_JUDGMENT_OUTSIDE:
        return outside_judge_problem(args, key, lane, taken, state, top)
    if any(r[0] == key for r in read_rows(state / LEDGER_NAME, top)):
        return None  # a later round of a key whose round 1 is recorded
    if any(r[0] == key and r[1] == 1 for r in read_running(state, top)):
        return None
    try:
        real = load_sibling("review_exempt").account_home()
        if real is None or Path.home().resolve() == Path(real).resolve():
            ha = load_sibling("hook_agent")
            claude = Path.home() / ".claude"
            on = ha.gate_on(claude) and ha.project_off({"cwd": str(Path(args.dir).resolve())}, claude) is None
            if not on:
                return None
    except Exception:  # fail-closed: a gate whose state cannot be read counts as on
        pass
    return (f"round 1 of second-judgment key {key} has no reservation of the Agent gate: the gate leaves one only for "
            f"a call of the project's second-judgment lane with the line `Verdict file: {key}-verdict.md`, so a "
            f"verdict written another way is not recorded. Show this to the user and run the second judgment as that "
            f"call; this session does not write the running rounds file.")


def remove_copy(copied: list, state: Path | None = None, top: Path | None = None) -> str | None:
    """Removes the verdict file a structure record copied, `copied` being [(path, (st_dev, st_ino), key, sha256)];
    None when it is gone, else why not. It stays when it is no longer the file this call made (take_back), and, with
    `state`, when the ledger has a row of that key with those bytes (the file is then a recorded verdict's) or cannot
    be read."""
    path, ident, key, digest = copied[0]
    if state is not None:
        try:
            if any(r[0] == key and r[5] == digest for r in read_rows(state / LEDGER_NAME, top)):
                return "RecordedVerdict"
        except Stop:
            return "LedgerUnreadable"
    return take_back(path, ident)


def record(args, state: Path, top: Path) -> str:
    """record_steps; a structure verdict's record that fails after it copied the verdict file and before its ledger
    row was written removes that file (the one this call made, and only when the ledger has no row of its bytes), so
    the same record command can run again. When the file cannot be removed, a file error (exit 5) that leaves it
    behind says what it takes: it is no ledger row, and --from-file refuses it while it is there. The verdict path is
    the normalized one everywhere (a `/` at its end is not part of it)."""
    copied = []
    try:
        return record_steps(args, state, top, copied)
    except Stop as exc:
        if copied and remove_copy(copied, state, top) is None:
            raise Stop(exc.code, f"{exc.reason}; the verdict file this call copied was removed, so nothing of it is "
                                 f"left: fix the cause above, then run the same record command again with the same "
                                 f"--from-file and --line2")
        shown = str(Path(args.verdict))
        key = args.key if args.key is not None else key_of(Path(args.verdict))
        if (exc.code != FILE_ERROR or args.from_file is None or not key.endswith(STRUCTURE_ENDING)
                or not os.path.lexists(shown)):
            raise
        raise Stop(exc.code, f"{exc.reason}; if the verdict file {shown} is there with no ledger row, it is "
                             f"only a copy of the saved return: fix the cause above, remove that file, then run the "
                             f"same record command again with the same --from-file and --line2")


def record_steps(args, state: Path, top: Path, copied: list) -> str:
    """The record. `copied` gets the verdict file's path once this call made it (a structure verdict's copy) and is
    emptied again when the ledger row is about to be written or the file was taken back."""
    key = args.key if args.key is not None else key_of(Path(args.verdict))
    if not KEY_RE.fullmatch(key):
        raise Stop(USAGE, f"not a key {key!r} (letters, digits and ._:/@+-, at most 200 characters); give one with "
                          f"--key")
    structure = key.endswith(STRUCTURE_ENDING)
    real = None
    if structure:
        if key != key_of(Path(args.verdict)):
            raise Stop(USAGE, f"(K check) {key} is a structure verdict and is recorded under its verdict file's own "
                              f"key only ({key_of(Path(args.verdict))}): --key {key} is refused (nothing recorded). "
                              f"Record it without --key.")
        if args.from_file is None:
            raise Stop(USAGE, f"{key} is a structure verdict: it is recorded only from the review lane's saved return, "
                              f"with --from-file and --line2 (nothing recorded)")
        real = load_sibling("review_exempt").account_home()
        if real is None or (args.home is not None and Path(args.home).resolve() != Path(real).resolve()):
            raise Stop(USAGE, f"{key} is a structure verdict: its saved return is read only under the account's home "
                              f"folder, so --home must be that folder or left out (nothing recorded)")
    taken = []
    unreserved = judge_round_problem(args, key, state, top, taken)
    if unreserved:
        raise Stop(USAGE, unreserved)
    if taken:  # the outside review tool's answer, checked against the runner's ledger
        data, h, m, l = verdict_counts(taken[0][0], Path(args.verdict))
        if taken[0][1]:
            make_verdict(Path(args.verdict), data)
    elif args.from_file is None:
        data, h, m, l = read_verdict(Path(args.verdict))
    elif structure:
        stale = new_lane_problem(args, key, state, top, Path(real))
        if stale:
            raise Stop(USAGE, stale)
        counted = unit_state(read_rows(state / LEDGER_NAME, top), key)["counted"]
        saved_args = argparse.Namespace(**{**vars(args), "home": Path(real)})  # the account's home, never HOME
        made = []
        data, h, m, l = copy_saved(saved_args, Path(args.verdict), lambda text: structure_problem(text, counted), made)
        copied.append((str(Path(args.verdict)), made[0], key, hashlib.sha256(data).hexdigest()))
    else:
        data, h, m, l = copy_saved(args, Path(args.verdict))
    digest = hashlib.sha256(data).hexdigest()
    ledger = state / LEDGER_NAME
    user, project = layer_files(Path(args.dir), args.home)
    cap, warns = rounds_cap(user, project, Path(args.dir))
    for w in warns:
        print(w, file=sys.stderr)

    def step(st: dict, otherwise: str) -> str:
        """The structure review line while the unit's state stands, else `otherwise`."""
        if not st["standing"]:
            return otherwise
        line = (f"next: structure review of {st['unit']}: {len(st['counted'])} verdicts with H above 0 since the last "
                f"structure review; no fix pass and no further review round of {st['unit']}. Dispatch a new review "
                f"lane under a name that has returned no verdict of {st['unit']}, with the line `Verdict file: "
                f"{Path(args.verdict).resolve(strict=False).parent / st['next_verdict']}`; the lane returns the "
                f"structure verdict without writing it, and it is recorded from its saved return with --from-file")
        if st["needs_user"]:
            line += (f". This is structure review {st['structures'] + 1} of {st['unit']}: it clears only with the "
                     f"user's decision recorded as well")
        return line + structure_rules_tail(Path(args.verdict).resolve(strict=False).parent, st["unit"], top)

    with locked_ledger(state, top) as (fh, rows):
        same = next((r for r in rows if r[0] == key and r[5] == digest), None)
        if same is not None:
            latest = max((r for r in rows if r[0] == key), key=lambda r: r[1])  # a later round decides the next step
            return (f"already recorded: {same[0]} round {same[1]}: H {same[2]} · M {same[3]} · L {same[4]}\n"
                    + step(unit_state(rows, key), next_step(latest[2], latest[1], cap))
                    + "\na new round needs a verdict with different bytes")
        if structure and unit_state(rows, key)["counted"] != counted:  # a verdict with H landed after the check
            gone = remove_copy(copied)
            left = ("the verdict file was removed" if gone is None
                    else f"the verdict file {Path(args.verdict)} is left ({gone}): remove it first")
            copied.clear()  # taken back (or not) here with its own message; record tries nothing more
            raise Stop(USAGE, f"the verdicts with H of {unit_state(rows, key)['unit']} changed while this structure "
                              f"verdict was checked, so it may lack their finding lines; nothing recorded and {left}. "
                              f"When the same lane returns again with a finding line per H of the verdicts counted "
                              f"now, record that saved return with --from-file; a verdict with H recorded after that "
                              f"lane started makes it no longer a new lane (its next return is refused by the "
                              f"new-lane check), so then dispatch a new review lane under a new name and record its "
                              f"saved return" + LANE_HELD)
        rnd = sum(1 for r in rows if r[0] == key) + 1
        copy = copy_name(key, rnd)
        keep_copy(state / copy, data, top)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fh.seek(0)
        current = fh.read()  # text, not a byte offset: a last line that ends in a wide character stays whole
        lead = HEADER if not current else ("" if current.endswith("\n") else "\n")
        fh.seek(0, 2)
        copied.clear()  # the row is written from here: the verdict file stays whatever follows
        row = (key, rnd, h, m, l, digest, stamp, copy)
        fh.write(lead + "\t".join(str(c) for c in row) + "\n")
        st = unit_state(rows + [row], key)
        if structure and unit_state(rows, key)["standing"]:
            nxt = (f"next: structure verdict r{rnd} of {st['unit']} recorded; before the next order or review of "
                   f"{st['unit']}, write the chosen option in main-{st['unit']}.md as the line "
                   f"`{KO_STRUCTURE['chosen']} {st['unit']}{STRUCTURE_ENDING} r{rnd} · <option> · <reason>`")
            if st["structures"] >= 2:
                nxt += " and record the user's decision"
        else:
            nxt = step(st, next_step(h, rnd, cap))
    return f"recorded: {key} round {rnd}: H {h} · M {m} · L {l} in {ledger}\n" + nxt


def status(args, state: Path, top: Path) -> str:
    rows = [r for r in read_rows(state / LEDGER_NAME, top) if args.key is None or r[0] == args.key]
    user, project = layer_files(Path(args.dir), args.home)
    cap, warns = rounds_cap(user, project, Path(args.dir))
    for w in warns:
        print(w, file=sys.stderr)
    out = []
    for key in dict.fromkeys(r[0] for r in rows):
        own = [r for r in rows if r[0] == key]
        out.append(f"{key}\t{len(own)}\t" + ", ".join(f"r{r[1]} H {r[2]} · M {r[3]} · L {r[4]} · sha256 {r[5][:12]}" for r in own))
    return "\n".join(out + [f"cap: {cap}"])


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(USAGE, message)


def parse(argv: list) -> argparse.Namespace:
    parser = Parser(prog="review_rounds.py")
    sub = parser.add_subparsers(dest="command")
    for name in ("record", "status"):
        p = sub.add_parser(name)
        p.error = parser.error
        p.add_argument("dir")
        if name == "record":
            p.add_argument("verdict")
            p.add_argument("--from-file", default=None)
            p.add_argument("--line2", default=None)
        p.add_argument("--key", default=None)
        p.add_argument("--home", default=None)
    args = parser.parse_args(argv)
    if args.command is None:
        raise Stop(USAGE, "usage: review_rounds.py <record|status> <dir> ...")
    if args.command == "record" and (args.from_file is None) != (args.line2 is None):
        raise Stop(USAGE, "--from-file and --line2 go together: the saved return and the second line of the return "
                          "you received")
    folder = Path(args.dir).expanduser()
    if not folder.is_dir():
        raise Stop(USAGE, f"not a folder: {args.dir}")
    args.dir = str(folder)  # the one expansion: the ledger, the layer files and the cap are all read for this folder
    args.home = Path(args.home).expanduser() if args.home else None
    return args


def main(argv: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parse(list(sys.argv[1:] if argv is None else argv))
        top, state = state_location(Path(args.dir), args.home)
        print((record if args.command == "record" else status)(args, state, top))
        return OK
    except Stop as exc:
        print(f"review_rounds: {exc.reason}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("review_rounds.py", main) if usage_log else main())
