#!/usr/bin/env python3
"""PreToolUse hook for Agent (and its older name Task) and SendMessage: the subagent call gate.

Reads one PreToolUse input (JSON) on stdin. It acts only on an install where the user chose, in /devenv:setup,
the baseline group that installs the tier agent definitions: the group of the `agents/*.md` targets of
baseline/manifest, read at run time, found in `groups` of ~/.claude/state/devenv-baseline.json with consent true.
Elsewhere every call passes with no output. Lean mode does not change what is refused or let through; only the note on
the length of a call's prompt (rule 5, Length note) needs it on. A call made inside a subagent (the input carries
agent_id) is checked the same way: Claude Code lets a subagent spawn subagents up to its depth limit.

Denied:
  0. A `fork` call (it inherits the session's model and the conversation) whose prompt has no line that is exactly
     FORK_LINE once stripped. A fork needs no `model` or `effort`.
  1. A call that does not name `model` or `effort` (empty counts as not named). Exempt: subagent_type
     `statusline-setup`, and `fork` (rule 0). A call without subagent_type is the `general-purpose` type. The
     exemption covers rules 1 to 3b only (model, effort, pins, name, required line): rules 4 and 5 judge an exempt
     type's prompt like any other.
     With Claude Code's CLAUDE_CODE_SUBAGENT_MODEL_FORCE on, a call cannot pass a model and definition models are
     ignored: only `effort` is required, rule 2 compares the effort pin only, and a name's model token is
     CLAUDE_CODE_SUBAGENT_MODEL (with that variable unset the main model runs, which a name cannot carry).
  2. A call whose subagent_type resolves (agent_def.py: project, user, then plugin definitions) to a definition
     that pins `model` or `effort` in its frontmatter, with a different value in the call. A pinned full model id
     (`claude-opus-5-5`) matches its alias (`opus`); `inherit` pins nothing. A type with no definition, or with
     no pinned value, is checked by rule 1 only.
  3. A call with a `name` (blank counts as none) whose type's definition does not pin both `model` and `effort`
     (no definition, one pin, or `model: inherit`): such a type is spawned without a name. With both pins, a name
     that is not `<task>-<model>-<effort>` (NAME_RE, at most NAME_MAX characters) or whose tokens are not the pinned
     values (the model token is the alias, `opus` for `claude-opus-5-5`).
  3c. Where the project layer's `## naming` holds `description: required` (rules_layer.naming), a call without a name
     (absent or blank) of a type whose definition pins both `model` and `effort`, unless FORCE is on with no
     CLAUDE_CODE_SUBAGENT_MODEL (forced_model() ""), whose description is empty, blank or fails the checks of rule 3
     (with FORCE on and a model, its model token is that model): description_problem. That key in the user layer, or
     with another value, gives one `WARNING:` line in `systemMessage` and is not applied; the section's other lines
     are the cycle skill's text. A type defined only in the CLAUDE_CONFIG_DIR folder has no definition here (the gate
     reads ~/.claude), so it is not held. The rules files are read for `## naming` only in a call this rule can hold
     (naming_rule): there an unreadable project layer is refused with its path, an unreadable user layer gives one
     `WARNING:` line, and a project candidate that is the user file is not read as the project layer. A model whose
     model_alias is no name token (MODEL_TOKEN_RE: `opus[1m]`, a Bedrock id) is not held either; where the project
     layer holds the line, the first such call of a session gives one `WARNING:` line in `systemMessage` naming the
     model (naming_off_notice; a project layer it cannot read gives none). Its marker <root>/state/agent-naming-off/
     <session id> is written only when the line goes out, so a call the gate cannot judge leaves it to the next call.
  3b. A call of a type whose definition sets `devenv-requires-line: <label>` (LINE_KEY; for a placed tier the placed
     file is read, so another definition of that name cannot drop it) without exactly one prompt line
     `<label>: <value>` (a `- ` or `* ` marker allowed) whose value starts with a criterion number (CRITERION: ① to
     ⑳ or a digit). The baseline sets it on the upgrade tier, whose routing rule asks for that line.
     A definition that sets `devenv-requires-order-line: Order file` (ORDER_KEY, read the same way; `Order file` is
     the only value it takes) asks for one prompt line `Order file: <absolute path>`, only where `## dispatch-check`
     holds a command for the call's cwd (rule 5 then checks that file); elsewhere it asks for nothing. It is a key of
     its own so that a gate older than it ignores it. The baseline sets it on the three implementation tiers
     (mechanical edit, default and upgrade). From a subagent (the input carries agent_id) such a call is denied
     with rule 5's subagent reason at once.
  4. Review rounds: a call whose prompt has a `Verdict file: <path>` line (relative to the call's folder) is a round
     of the review key that file names (review_rounds.key_of: `x-verdict.md` and `x-verdict.r2.md` are both `x`).
     Denied: two such lines, a name that is no key, a verdict already at that path whose bytes have no row of that
     key in the round ledger (review_rounds.py; record it first), a key with a reserved round whose verdict file
     changed but is not recorded (record it first, whatever path or time the next call has), a round past the cap of
     `## review-rounds` unless review_exempt.py check --require-key-in-question exempts that round number, and a
     round of a key whose previous call is still running. Past the cap means more rounds than the cap, or as many
     with H 0 in the last one: when the round that reaches the cap is recorded with H above 0, the next round is
     its one confirmation round, which checks only that those findings are closed and needs no exemption. A call
     that passes reserves its round under the ledger's lock (review_rounds RUNNING_NAME); the reservation ends when
     the round is recorded, and one within the cap whose verdict file is unchanged also lapses after
     review_rounds.RESERVE_SECONDS (review_rounds.live_running). A reservation whose call was refused after this gate
     let it through (by another hook or the user) is let go by the key's next call, once the session record shows the
     refusal and no lane of the call exists (review_rounds.never_started). This rule is judged after rule 5, so a call
     another engine rule refuses reserves nothing. A link anywhere below the repository
     toplevel in the ledger's path is a refusal. Outside a git repository the ledger has no place: the round is not counted, the call
     passes this rule, and one `systemMessage` line says so (the other rules still apply).
  5. Order check: when `## dispatch-check` holds `command: <command line>` lines (user layer ~/.claude/devenv.local.md,
     then the project layer's devenv.local.md; every layer's commands run, so the project layer adds a check and cannot
     drop the user's; a project layer command that is the same check as a user layer one is left out: command_key)
     and the prompt has an `Order file: <path>` line (a `- ` marker and backticks allowed), a call
     whose prompt has two such lines, a path that is not absolute or not a file, or any command that exits other than
     0 is denied. Each command is split like a POSIX shell line (no shell runs it), gets the order path as its last
     argument, runs in the project toplevel with no stdin, and all of them end within CHECK_SECONDS of the hook's
     start (hooks.json gives this hook a longer `timeout`: Claude Code lets the call through when a PreToolUse hook
     itself times out, so the gate must refuse first); a command that
     cannot start or does not finish in time is a refusal too. The reason quotes the first CHECK_LINES output lines.
     A project layer file that may come from the repository and not from the user (rules_layer.local_is_own) runs no
     command: where it holds one, the call is refused before any layer's command runs.
     A prompt without the line runs no check: the gate cannot tell an order from any other prompt (the engine's own
     order format is judged by `dispatch order`, one command this section can hold; rule 3b makes the types that
     ask for the line carry it). Where a command is set, a call from a subagent (the input carries agent_id) whose
     prompt has the line is denied before any command runs: only the main session dispatches an order.
     Warnings: a check that exits 0 may print the engine's grade warning (GRADE_WARNINGS, exactly as the engine's order
     check prints it, and SKIPPED_WARNING), its grade line (dispatch_check GRADE_LINE: fixed words, grades and
     numbers, matched whole) and its tree branch warning and seal note (dispatch_check BRANCH_WARNING and SEALED_NOTE:
     fixed words with a branch name of [A-Za-z0-9._/-] or a number); any other output line is not handed on. The call goes ahead and those
     lines (at most ADVICE_LINES, each cut to ADVICE_CHARS) are returned as `hookSpecificOutput.additionalContext`,
     the string Claude Code adds to the model's context next to the tool result; no `permissionDecision` is set, so
     the permission flow stays as it was. `systemMessage` and
     an allowed call's `permissionDecisionReason` reach the user or a debug log, not the model, and are not used for
     this. A refused call carries no warning context: its reason, which the model sees, holds the first CHECK_LINES
     output lines (each cut to 200 characters), failure lines first, leaving out any line with a control or format
     character (Unicode Cc, Cf).
     Length note (call_note): a main session's call the gate lets through, of a type other than `fork` and the exempt
     ones, whose prompt has an `Order file:` line with a value and is over CALL_CHARS characters gets one more such
     line, after the others (so it is left out when they fill ADVICE_LINES): the length, the limit and what belongs in
     the call, with no word of the prompt. It comes only where lean mode is on (a lean state that cannot be read counts
     as on), on every such call, with or without a command. It never refuses or changes a call, and an error while it is
     made leaves the call without it. Limits: the prompt already written stays in the context, nothing makes the next
     call shorter, and a message (SendMessage) or a call without the line is not measured.
  5a. Order line value (value_problem, u2b G1, ordfile), judged first in rule 5, before the structure gate, the
     commands and the subagent refusal, with or without a command, inside git or not: each `Order file:` value
     (backticks around it dropped as field_values drops them) that holds `-order.md` in any case is made into a path
     as named_orders makes it (`~` expanded, a relative path from the cwd), and refuses the call unless that path
     ends in `-order.md` (case folded) and is a regular file (a link followed) that can be read, whose every name,
     after resolve, is an entry of its folder's listing written the same way or the one entry equal to it once both
     are NFC (listed_as_on_disk; a folder that cannot be listed for lack of permission is not compared, any other
     listing error refuses). A path with a space passes; text stuck to the path, a missing file and a name in another
     case than on disk do not. A value without `-order.md` is left to the other rules. The value as written, not its
     resolved path, goes on to the later checks.
  5b. Seal (seal_problem), judged after rule 5's commands and before rule 4, with or without a command: from a cwd
     inside a git repository, an `Order file:` value whose name ends in `-order.md` (as the structure gate reads it)
     that sits directly in an area folder of its repository's records_root (`<records_root>/<area>/<name>-order.md`,
     the default records_root included) and has no seal `<improve_root>/state/dispatch-seal/<name>.json`: its close
     would fail, so the call is denied and told to run `dispatch order` first. Only the file's presence is read. An
     order elsewhere, or one whose records_root does not resolve, is not judged.
  6. Second judgment lane, judged before every other rule (so for the exempt types and in subagents too, and a
     refused call runs no order check and reserves no round): a call that is the second judgment of a unit, of a
     type in rules_layer SECOND_JUDGMENT_LANES (case ignored) or of any type with a `Verdict file:` whose review key
     (review_rounds.key_of: `<name>-judge-verdict.md`, `<name>-judge-verdict.r<N>.md`, `<name>-judge.md` and
     `<name>-judge` all give `<name>-judge`) ends in review_rounds.JUDGE_SUFFIX (case ignored), whose type is not the
     lane that `rules_layer.py second-judgment <cwd>` prints. Where that command exits 3 (the lane cannot be read),
     every such call is denied with its reason; it never falls back to the default lane. Where the lane is the outside
     review tool (rules_layer SECOND_JUDGMENT_OUTSIDE), no Agent call is the lane: every such call is denied, whatever
     its type, with OUTSIDE_JUDGE_NOTE added, and no round is reserved (review_rounds.py takes that judgment from the
     cross-verify runner's ledger instead). A call of a second-judgment
     type also carries exactly one such `Verdict file:` line, so the round it reserves is the one review_rounds.py
     records (round 1 of a `-judge` key is recorded only with that reservation). The final judge's calls name
     verdict files of other keys and pass this rule.
  7. Messages (SendMessage): a message of the main session to a lane whose newest line in the lane record (below)
     names a unit the structure gate refuses: an `order=` target's name without `-order.md` is the unit, judged even
     when it has a closed marker; a `verdict=` target's review key is judged as rule 4 judges it (a closed unit
     passes). One refused target refuses the message. The recipient is `to` without a trailing ` [ref]` and the
     spaces around it, case kept; an agent id `a<name>-<16 hex digits>` is read as that name. A subagent's message
     (judged before any file is read), a shutdown request (an object or its JSON text), an empty message, a recipient
     with no line, a newest line that is not a record line or names no target, a cwd outside a git repository and a
     message the gate cannot judge (its state, the paths, the ledger or the record unreadable) pass with no output:
     only rule 7 judges a message, and what it cannot judge goes ahead. A line that does not decode is left out.
  8. A call whose prompt has a `Verdict file:` line naming a structure verdict (its review key ends in
     review_rounds.STRUCTURE_ENDING) and whose type is not a review type (review_type: its definition's `## Return`
     holds hook_return.VERDICT_RULE; a placed name is read from the placed file; `general-purpose` and `fork` have
     none), judged after rule 6 and before every other rule, so a refused call reserves no round and records no lane.
The reason names the missing argument, the pinned and the given values, or the name and the values it should carry.

Lane record (record_lane): each Agent call the gate lets through with a `name` (blank, a tab or a line break: none),
from a cwd inside a git repository and from the main session or a subagent alike, appends one line to
`<improve_root>/state/lane-units.tsv` (LANES_NAME): the name, the UTC time and a cell per target, `order=<absolute
path>` for each `Order file:` value ending in `-order.md` and `verdict=<absolute path>` for a single `Verdict file:`
value naming a review key, tab-separated, appended only, with no header. A line with no target means the lane of that
name has no known unit; it is added only to a record that is already there, so a repository that names no order and
no verdict gets no record. A refused call writes no line, and a line that cannot be written never refuses a call. The
write guard (hook_read.py) keeps tool calls from writing it, as it does the round ledger.

Structure gate (review_rounds.gate_problem): rule 4 asks it under the ledger's lock after the check of a written,
unrecorded round and before the cap's exemption and the reservation, so a unit that needs a structure review runs no
round of its keys, not even an exempted one, and a refused call reserves nothing; a key of a unit with a closed marker
passes it. Rule 5 asks it first, also where `## dispatch-check` holds no command, for every `Order file:` value (made
absolute from the cwd after `~`) whose name ends in `-order.md` in any case, from a cwd inside a git repository; one
refused value refuses the call: the name without that ending is the unit, judged even when the unit has a closed
marker, and a ledger or paths that cannot be read refuse the call. The user's decision and the user's word that opens
a unit are read with review_exempt.py check --require-key-in-question.

Off for one repository: when `## project-off` of the user layer (~/.claude/devenv.local.md; a project file's section
is never read) lists the main worktree of the call's cwd with `agent-gate`, every call there passes unjudged. The first such call of
a session shows one `systemMessage` saying the gate is off there; a marker <root>/state/agent-gate-off/<session id>
remembers it. With no usable session id, or a marker that cannot be written, the notice shows on every call. The
SessionStart notice and the doctor line `project-off` say so too.

Fail-closed: where the gate is on, a call it cannot judge (input that is not a PreToolUse object, unknown
arguments, an unreadable or malformed baseline state, an unreadable manifest, definition, install record, rules
file, round ledger or verdict, or an internal error) is denied with a reason that starts `[devenv] Denied: the Agent
gate cannot judge this call:` and names what broke. A call another tool's input names passes. Only where the gate is
known to be off, or cannot be known to be on because the baseline state file does not exist, does such a call pass,
with no output: an install without the state file never chose the group.

While developer mode is on, each call judged here leaves one line with its reason codes (usage_log.verdict) once the
answer is out.

`--root DIR` (tests and replay only; no environment variable changes it) replaces ~/.claude: the baseline state,
the user agents folder and the install record are read under it. Exit code: always 0.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MESSAGE_TOOL = "SendMessage"
TOOLS = ("Agent", "Task", MESSAGE_TOOL)
LANES_NAME = "lane-units.tsv"  # one line per named Agent call the gate let through
FORK = "fork"
EXEMPT = ("statusline-setup",)
FORK_LINE = "FORK_REASON: conversation-context"  # the one prompt line a fork is called with
DEFAULT_TYPE = "general-purpose"
OFF_NOTICE_PARTS = ("state", "agent-gate-off")  # one empty-ish marker per session that has seen the off notice
NAMING_OFF_PARTS = ("state", "agent-naming-off")  # the same, for the notice that rule 3c holds no call (no name token)
SESSION_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
LINE_KEY = "devenv-requires-line"  # a definition key: the label of one prompt line every call of that type carries
CRITERION = re.compile(r"[\u2460-\u2473]|[0-9]")  # the line's value starts with a criterion number (① or 1)
NAME_MAX = 64
ORDER_FIELD = "Order file"  # the prompt line naming the order a `## dispatch-check` command checks
ORDER_KEY = "devenv-requires-order-line"  # a definition key whose value `Order file` asks for that prompt line
ORDER_ENDING = "-order.md"
DISPATCH_SECTION = "dispatch-check"
CHECK_SECONDS = 300  # from the hook's start, for all the commands of one call; below the hook's `timeout` in hooks.json
STARTED = time.monotonic()
CHECK_LINES = 3  # output lines of a failing check shown in the reason
WARNING_HEAD = "WARNING:"  # a passing check's output line that starts with this may be handed to the model
ADVICE_LINES, ADVICE_CHARS = 10, 300  # at most this many warning lines, each cut to this many characters
# The advice line of a structure review call that passes while a round of its unit is reserved and unrecorded: that
# round's key and number, and what the N check refuses; facts only, no step. Within ADVICE_CHARS with the longest key
# and round (196 and 6 characters).
STRUCTURE_NOTE = "{} r{} is reserved, unrecorded; N check refuses structure lanes not started after every unit row"
# Rule 4's refusal for a running round: what to do when its lane ended without a verdict, its call started none, or
# whether it did is not known. It follows the sentence that says when the reservation ends.
WAKE_LANE = (" If its lane started and ended without a verdict, do not wait: send that lane a message (SendMessage to "
             "its name, or to its agent id when it has none) to finish this round; the reservation is its own. A call "
             "refused before its lane started holds no round: the next call after the session record shows the refusal "
             "passes. When the session ended before a named call's result was recorded, whether its lane runs is not "
             "known: send a message to that name (SendMessage) to see whether the lane answers; if it does not, the "
             "reservation ends only as said above.")
# The prompt of a call with an order file is enough within this many characters; over it the call goes ahead with
# CALL_NOTE. If one project wants another value, move it to `## lean-limits`.
CALL_CHARS = 800
CALL_NOTE = ("[devenv] This call's prompt is {n} characters and this gate let the call through. The order file holds "
             "the task, so {limit} are enough: the file lines, the lines the agent type asks for, and what the order "
             "does not say. Keep the next call with an order file within {limit}.")
VERDICT_FIELD = "Verdict file"  # the prompt line naming the file a review role writes its verdict to
# Rule 6's added fixed text where the project's second-judgment lane is the outside review tool (no Agent call runs
# it): where the runner runs (its area folder made first), how the answer is recorded, and the two checks the main
# session makes around the runner
# (the same as /devenv:cross-verify's search before a call and its events file check, step 7)
OUTSIDE_JUDGE_NOTE = ("This project's second judgment runs on the outside review tool, not as an Agent call: run "
                      "stage 1 of the cross-verify runner (cross_verify_run.py) with `--area <verdict folder>/.xv` and "
                      "`--name <name>-judge` (`<name>-judge-r<N>` for round N), then record the verdict file with "
                      "`review record`, which takes the runner's answer from its ledger. "
                      "If the `<verdict folder>/.xv` folder does not exist, create it first: the runner refuses an "
                      "`--area` that is not an existing folder. "
                      "Before `call`, search every file in the call's work folder for the home folder path, the git "
                      "user name, the git user email and secret-shaped values, and send nothing if one is found. "
                      "Before `record`, read the events file of the completed attempt and record nothing if it read a "
                      "file outside the work folder.")
ACCOUNT_HOME = None  # the account's home for the exemption check; None reads it from the account database (tests set it)
# `<task>-<model>-<effort>`: the model token is a family word (checked against the pin), the effort one of Claude
# Code's levels. The task is lower-case words joined by single hyphens.
NAME_RE = re.compile(r"(?P<task>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<model>[a-z]+)-(?P<effort>low|medium|high|xhigh|max)")
# NAME_RE's model token: a model whose model_alias is not one (`opus[1m]`, a Bedrock id) cannot be carried by a
# description, so rule 3c does not hold its calls (as with a forced model the gate cannot read)
MODEL_TOKEN_RE = re.compile(r"[a-z]+")


class Skip(Exception):
    """The gate cannot judge this call; where the gate is on, it is refused with the reason."""


class NotOwn(Skip):
    """The order check of a project layer file that may come from the repository (rules_layer.local_is_own): it is not
    run, and the call is refused with this text. `path` is the file, `why` local_is_own's reason."""

    def __init__(self, text, path, why):
        super().__init__(text)
        self.path, self.why = path, why


TELL_USER, TELL_RETURN = "show this to the user, who", "say this in your return for the user, who"


class Refusal(str):
    codes = ()  # its reason codes (usage_log.REASONS), read at the exit; the text prints as it is


def coded(code, text):
    """`text` with the reason code `code`; None (no refusal) and a text that has a code already, the one given nearest
    to the judgement, stay as they are."""
    if text is not None and not getattr(text, "codes", ()):
        text = Refusal(text)
        text.codes = (code,)
    return text


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_hook_agent_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The only warning lines handed to the model (main decision 3): the engine's grade warning W4 and its one variable
# line with an error class name, taken from dispatch_check (GRADE_WARNINGS, SKIPPED_WARNING), the one place that
# prints them, its grade line (gradeplan G5: GRADE_LINE, fixed words, grades and numbers, matched whole), and its tree
# branch warning and seal note (closepre D3, D4: BRANCH_WARNING with a branch name of a fixed character set,
# SEALED_NOTE with a number). Any other line, text a project layer command or an order's own words could put there
# included, is not handed on; when the order check cannot be loaded, no line is.
try:
    _ORDER_CHECK = load_sibling("dispatch_check")
    GRADE_WARNINGS, SKIPPED_WARNING = tuple(_ORDER_CHECK.GRADE_WARNINGS), _ORDER_CHECK.SKIPPED_WARNING
    PATTERN_LINES = (SKIPPED_WARNING, _ORDER_CHECK.GRADE_LINE, _ORDER_CHECK.BRANCH_WARNING, _ORDER_CHECK.SEALED_NOTE)
except Exception:  # a broken sibling must not stop the gate: no warning line is handed on then
    GRADE_WARNINGS, SKIPPED_WARNING = (), re.compile(r"(?!)")
    PATTERN_LINES = (SKIPPED_WARNING,)


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def gate_on(claude: Path) -> bool:
    """True when the tier definitions' group is chosen with consent. Raises Skip when that cannot be read."""
    path = claude / "state" / "devenv-baseline.json"
    try:
        state = json.loads(load_sibling("devenv_state").regular_text(path))  # a FIFO raises OSError, not blocks
    except FileNotFoundError:
        return False
    except (OSError, ValueError) as exc:
        raise Skip(f"baseline state unreadable: {path} ({type(exc).__name__})")
    if not isinstance(state, dict):
        raise Skip(f"baseline state is not an object: {path}")
    if "consent" in state and not isinstance(state["consent"], bool):
        raise Skip(f"baseline state consent is not true or false: {path}")
    chosen = state.get("groups")
    if "groups" in state and (not isinstance(chosen, list) or not all(isinstance(g, str) for g in chosen)):
        raise Skip(f"baseline state groups is not a list of names: {path}")
    if state.get("consent") is not True or not isinstance(chosen, list):
        return False
    try:
        _, groups = load_sibling("baseline_sync").read_manifest(SCRIPTS.parent / "baseline")
    except Exception as exc:  # the manifest decides which group is the tier group
        raise Skip(f"baseline manifest unreadable ({type(exc).__name__}: {exc})")
    tier_groups = {g for target, g in groups.items() if target.startswith("agents/")}
    return bool(tier_groups & set(chosen))


def placed_reference(kind: str, claude: Path, ad):
    """(path, {"model", "effort"}, frontmatter) the baseline placed for this type name, or None when the baseline places no agent
    of that name. The placed file under ~/.claude/agents/ is the reference (the evidence guard keeps tool calls
    from changing it); when it is missing or unreadable, the bundle's own copy is."""
    _, groups = load_sibling("baseline_sync").read_manifest(SCRIPTS.parent / "baseline")
    names = {t[len("agents/"):-len(".md")].casefold(): t for t in groups if t.startswith("agents/") and
             t.endswith(".md")}
    target = names.get(kind.strip().casefold())
    if target is None:
        return None
    for path in (claude / target, SCRIPTS.parent / "baseline" / "files" / target):
        try:
            fields = ad.frontmatter(path)
        except ad.Broken:
            continue
        return path, ad.describe(fields), fields
    return None


def review_type(kind: str, claude: Path, cwd: Path) -> bool:
    """True when the type's definition is a review type: its `## Return` section holds the verdict file rule
    (hook_return.VERDICT_RULE). A placed name is read from the placed file (as rule 3b), any other from the definition
    agent_def resolves; a type with no definition (`general-purpose`, `fork`) is not. A placed file or a `## Return`
    that cannot be read gives False; only a definition agent_def reports BROKEN or RECORD for raises Skip."""
    ad = load_sibling("agent_def")
    reference = placed_reference(kind, claude, ad)
    if reference is not None:
        found = {"found": True, "path": str(reference[0])}
    else:
        found, code = ad.resolve(kind, ad.local_definitions(cwd, claude), claude, {})
        if code in (ad.BROKEN, ad.RECORD):
            raise Skip(f"definition of {kind} unreadable: {found.get('reason')}")
    hr = load_sibling("hook_return")
    section = hr.return_section(found)
    return section is not None and hr.VERDICT_RULE in section


def project_off(data: dict, claude: Path) -> str | None:
    """The repository key when the user layer's `## project-off` lists the repository of the call's cwd with
    `agent-gate`, else None."""
    cwd = data.get("cwd")
    cwd = cwd if isinstance(cwd, str) and Path(cwd).is_dir() else str(Path.cwd())
    rules = load_sibling("rules_layer")
    devices, key, _ = rules.project_off_here(claude / rules.NEW_NAME, cwd)
    return (key or cwd) if "agent-gate" in devices else None


def off_notice(data: dict, claude: Path, repo: str):
    """One systemMessage the first time a session's call is skipped for `## project-off`, then None. A session that
    cannot be remembered (no usable session id, or a marker that cannot be written) gets the notice on every call."""
    text = (f"[devenv] Agent gate off in this repository ({repo}): `## project-off` in ~/.claude/devenv.local.md "
            f"lists it with agent-gate, so subagent calls here are not checked.")
    tail = once_per_session(claude, OFF_NOTICE_PARTS, data.get("session_id"), repo)
    return None if tail is None else {"systemMessage": text + " " + tail}


def once_per_session(claude: Path, parts: tuple, session, body: str) -> str | None:
    """None when `session` has a marker under `parts` already; else the sentence that ends the notice: it writes the
    marker (`body` in it) and says the notice shows once, or says why it cannot remember the session (no usable
    session id, or a marker that cannot be written) and that the notice shows on every call."""
    if not isinstance(session, str) or not SESSION_KEY.fullmatch(session):
        return "No session id to remember this notice by, so it shows on every call."
    marker = claude.joinpath(*parts, session)
    try:
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)  # a file in the folder's place raises here, not below
        except FileExistsError as exc:
            raise OSError(f"not a folder: {marker.parent}") from exc
        with open(marker, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(body + "\n")
    except FileExistsError:
        return None if marker.is_file() else ("Could not remember this notice (the marker is not a file), so it shows "
                                              "on every call.")
    except OSError as exc:
        return f"Could not remember this notice in {marker.parent} ({type(exc).__name__}), so it shows on every call."
    return "Shown once per session."


def naming_off_notice(data: dict, claude: Path, cwd: Path, model: str) -> str | None:
    """The `WARNING:` line, without its last sentence, for a call rule 3c would hold but for its model, whose
    model_alias is no name token (`opus[1m]`, a Bedrock id), where the project layer holds `description: required`
    and the session has no NAMING_OFF_PARTS marker yet; else None. A project layer it cannot read gives none and
    refuses nothing. It writes no marker: the caller does (once_per_session) only when the line goes out."""
    session = data.get("session_id")
    if isinstance(session, str) and SESSION_KEY.fullmatch(session) \
            and claude.joinpath(*NAMING_OFF_PARTS, session).is_file():
        return None
    required, _, problem = naming_rule(claude, cwd)
    if problem or not required:
        return None
    return (f"WARNING: `description: required` (the project layer's `## naming`) is not applied to calls without a "
            f"`name` here: their model {model!r} gives no name token for `<task>-<model>-<effort>`. Use a model "
            f"alias that does (opus, sonnet, haiku or a claude-<family>-... id) in CLAUDE_CODE_SUBAGENT_MODEL or the "
            f"definition's `model` to have descriptions checked.")


def model_matches(pinned: str, given: str) -> bool:
    pinned, given = pinned.strip().lower(), given.strip().lower()
    return pinned == given or given in re.split(r"[-_.:@\s]+", pinned)


def pinned_values(found: dict) -> dict:
    """{"model", "effort"}: the value a definition pins, or None (absent, empty, or `inherit` for the model)."""
    out = {}
    for key in ("model", "effort"):
        value = found.get(key)
        value = value.strip() if isinstance(value, str) else ""
        out[key] = value if value and not (key == "model" and value.lower() == "inherit") else None
    return out


def model_alias(pinned: str) -> str:
    """The family word a name carries for a pinned model: the alias itself, or the word after `claude-` of a
    full id (`claude-opus-5-5` -> `opus`)."""
    pinned = pinned.strip().lower()
    m = re.fullmatch(r"claude-([a-z]+)(?:[-_.@].*)?", pinned)
    return m.group(1) if m else pinned


def forced_model():
    """None when CLAUDE_CODE_SUBAGENT_MODEL_FORCE is off. When it is on ("1", "true", "yes" or "on"), the model every
    subagent runs on: CLAUDE_CODE_SUBAGENT_MODEL, or "" for the main conversation's model, which the hook cannot
    read (code.claude.com/docs/en/sub-agents, "Run every subagent on one model")."""
    if os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL_FORCE", "").strip().lower() not in ("1", "true", "yes", "on"):
        return None
    return os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL", "").strip()


def name_problem(name, kind: str, pins: dict, where, forced=None) -> str | None:
    """The reason a call's `name` is refused, or None. No name (absent or blank) is fine. A name only goes on a type
    whose definition pins both model and effort, as `<task>-<model>-<effort>` with those values."""
    if name is None or (isinstance(name, str) and not name.strip()):
        return None
    if not isinstance(name, str):
        return f"[devenv] Denied: this Agent call's `name` is not a string (subagent_type {kind})."
    name = name.strip()
    if forced == "" and pins["effort"]:
        return (f"[devenv] Denied: this Agent call names `{name}`, but with CLAUDE_CODE_SUBAGENT_MODEL_FORCE on and no "
                f"CLAUDE_CODE_SUBAGENT_MODEL, subagents run on the main conversation's model, which the gate cannot "
                f"read, so a name cannot carry it. Spawn it without a name.")
    if not (pins["model"] and pins["effort"]):
        return (f"[devenv] Denied: this Agent call names `{name}`, but subagent_type {kind} pins no model and effort "
                f"(both are needed). A named spawn of such a type is not held to the call's effort; spawn it without "
                f"a name, or use a type whose definition pins both.")
    m = NAME_RE.fullmatch(name)
    if m is None or len(name) > NAME_MAX:
        return (f"[devenv] Denied: the name `{name}` is not `<task>-<model>-<effort>` (lower-case letters, digits "
                f"and single hyphens, at most {NAME_MAX} characters). Example: `fix-auth-"
                f"{model_alias(pins['model'])}-{pins['effort'].lower()}`.")
    model, effort = model_alias(pins["model"]), pins["effort"].lower()
    if m.group("model") != model or m.group("effort") != effort:
        return (f"[devenv] Denied: the name `{name}` says model {m.group('model')}, effort {m.group('effort')}; "
                f"subagent_type {kind} runs with model {model}, effort {effort} ({where}). The name carries the "
                f"values that run.")
    return None


def description_problem(description, kind: str, pins: dict, where) -> str | None:
    """Rule 3c: the reason a call without a name is refused where the project layer's `## naming` sets
    `description: required`, or None: its description, stripped, must pass the checks a name passes (NAME_RE, at most
    NAME_MAX characters, the model and effort tokens of `pins`). The caller asks only for a type whose definition pins
    both and when the model is known (forced_model() is not "") and its model_alias is a model token
    (MODEL_TOKEN_RE)."""
    model, effort = model_alias(pins["model"]), pins["effort"].lower()
    head = (f"[devenv] Denied: this Agent call has no `name`, and the project layer's `## naming` sets "
            f"`description: required`, so its description carries the name: ")
    fix = (f" Pass a `name`, or write the description as `<task>-<model>-<effort>` with the values that run "
           f"(for example `fix-auth-{model}-{effort}`).")
    text = description.strip() if isinstance(description, str) else ""
    if not text:
        return head + "the description is empty." + fix
    m = NAME_RE.fullmatch(text)
    if m is None or len(text) > NAME_MAX:
        return (head + f"`{text}` is not `<task>-<model>-<effort>` (lower-case letters, digits and single hyphens, "
                       f"at most {NAME_MAX} characters)." + fix)
    if m.group("model") != model or m.group("effort") != effort:
        return (head + f"`{text}` says model {m.group('model')}, effort {m.group('effort')}; subagent_type {kind} "
                       f"runs with model {model}, effort {effort} ({where})." + fix)
    return None


def field_values(prompt, field: str) -> list:
    """The values of the prompt's `<field>: <value>` lines (a `- ` or `* ` list marker allowed; backticks around the
    value dropped)."""
    if not isinstance(prompt, str):
        return []
    pattern = re.compile(rf"^\s*(?:[-*]\s+)?{re.escape(field)}:(.*)$")
    return [m.group(1).strip().strip("`").strip() for m in map(pattern.match, prompt.splitlines()) if m]


def record_lane(name, prompt, cwd: Path) -> None:
    """Appends one line to `<improve_root>/state/lane-units.tsv` (LANES_NAME) for a named Agent call the gate let
    through: the name, the UTC time, then one cell per target: `order=<absolute path>` for each `Order file:` value
    whose name ends in `-order.md` (made as order_problem makes it), and `verdict=<absolute path>` when the prompt has
    one `Verdict file:` value that names a review key (made as review_problem makes it); a path with a tab or a line
    break is left out. A name that is not a non-blank text, or that holds a tab or a line break, and a cwd outside a
    git repository write nothing; the name is written without the spaces around it. A line with no target is added
    only to a record that is already there. The line is written with one os.write and no lock (if lines are ever found mixed,
    append under review_rounds.locked_ledger). Any error is swallowed: a record that cannot be written never refuses
    the call."""
    try:
        if not isinstance(name, str) or not name.strip() or any(c in name for c in "\t\r\n"):
            return
        if load_sibling("rules_layer").git_layers(cwd)[0] is None:
            return
        rr = load_sibling("review_rounds")
        targets = [f"order={p}" for p in (Path(cwd, os.path.expanduser(v)) for v in field_values(prompt, ORDER_FIELD))
                   if p.name.casefold().endswith("-order.md")]
        verdicts = field_values(prompt, VERDICT_FIELD)
        if len(verdicts) == 1 and verdicts[0]:
            path = Path(verdicts[0]).expanduser()
            path = path if path.is_absolute() else cwd / path
            if rr.KEY_RE.fullmatch(rr.key_of(path)):
                targets.append(f"verdict={path}")
        targets = [t for t in targets if not any(c in t for c in "\t\r\n")]
        state_top, state = rr.state_location(cwd)
        line = ("\t".join([name.strip(), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *targets]) + "\n").encode("utf-8")
        # a line with no target is only added to a record that is there (FileNotFoundError, swallowed below), so a
        # repository that never names an order or a verdict gets no state folder
        fd = rr.open_nofollow(state / LANES_NAME, os.O_WRONLY | os.O_APPEND | (os.O_CREAT if targets else 0), state_top,
                              make_dirs=bool(targets))
        try:
            # one write call; if the system writes only part of the line, the next line is joined to it, and a lane
            # whose newest line is so broken has no known unit (its messages pass)
            os.write(fd, line)
        finally:
            os.close(fd)
    except Exception:  # the call was let through: a record that cannot be written does not change that
        return


def layer_files(claude: Path, cwd: Path):
    """(rules_layer module, project toplevel or cwd, [(layer, rules file or None)]): the user layer under `claude`
    (as `## project-off` reads it), then the project layer of the cwd's repository."""
    rules = load_sibling("rules_layer")
    top, main = rules.git_layers(cwd)
    project, _ = rules.project_file(top, main) if top is not None else rules.project_file(cwd)
    return rules, (top or cwd), [("user", claude / rules.NEW_NAME), ("project", project)]


def dispatch_commands(rules, layers) -> list:
    """[(layer, file, command)] for every `command:` line of `## dispatch-check`, user layer first. Every layer's
    commands run: the project layer adds a check and cannot drop the user's. A project layer command that is the same
    check as a user layer one (command_key: the entry form `devenv_engine.py dispatch order` and the module form
    `dispatch_check.py order` are one) is left out, so `dispatch order`, which seals once, is not run twice (main
    decision 4). Raises Skip for an unreadable file, and NotOwn for a project layer file that holds a command and is
    not the user's own (rules_layer.local_is_own), whatever the user layer holds. The user layer's file is the user's,
    also where the project layer is that same file (a cwd of HOME)."""
    out, user_file = [], dict(layers).get("user")
    for layer, path in layers:
        if path is None or not Path(path).is_file() or Path(path).name != rules.NEW_NAME:
            continue
        try:
            found = rules.section_lines(path, DISPATCH_SECTION)
        except (OSError, UnicodeDecodeError) as exc:
            raise Skip(f"rules file unreadable: {path} ({type(exc).__name__})")
        commands, why = [(layer, path, raw) for key, raw, _ in found if key == "command"], []
        if commands and layer == "project" and not rules.same_file(path, user_file) \
                and not rules.local_is_own(path, why):
            todo = ("makes git answer (the command above shows why it does not); then call again."
                    if why[0].startswith(rules.NO_ANSWER) else
                    f"reads the file's `## {DISPATCH_SECTION}` section and either deletes it or, to keep the check, "
                    f"makes the file their own: a regular file in `.claude` at the top of the repository that git "
                    f"does not track, with at least one line changed after reading it.")
            raise NotOwn(f"the order check in {path} is not run: {why[0]}, so its command may come from the repository "
                         f"and not from the user. This session changes neither the file nor what git tracks: "
                         f"{TELL_USER} {todo}", path, why[0])
        out += commands
    user = {command_key(raw) for layer, _, raw in out if layer == "user"}
    return [c for c in out if c[0] == "user" or command_key(c[2]) is None or command_key(c[2]) not in user]


def naming_rule(claude: Path, cwd: Path) -> tuple:
    """(required, warnings, refusal or None) of `## naming` (rules_layer.naming) for a call rule 3c can hold whose
    description is off the rule (description_problem), the one call whose decision that section can change. A
    project candidate that is the user file (the same file by identity, a link or another path to it: a cwd of HOME
    outside git) is not the project layer. The project layer unreadable is a refusal naming the file; the user layer,
    whose `## naming` only warns, unreadable is one warning."""
    rules, _, ((_, user), (_, project)) = layer_files(claude, cwd)
    try:
        if project is not None and Path(project).samefile(user):
            project = None
    except OSError:  # one of them is missing: not the same file
        pass
    try:
        warns = rules.naming(user, None)[1]
    except (OSError, UnicodeDecodeError) as exc:
        warns = [f"WARNING: rules file unreadable: {user} ({type(exc).__name__}); its `## naming` was not read"]
    try:
        required, more = rules.naming(None, project)
    except (OSError, UnicodeDecodeError) as exc:
        return False, warns, (f"[devenv] Denied: the Agent gate cannot judge this call: the project layer {project} "
                              f"cannot be read ({type(exc).__name__}), and its `## naming` decides whether a call "
                              f"without a `name` is held to the naming rule. Fix that file, or pass a `name` "
                              f"(`<task>-<model>-<effort>`).")
    return required, warns + more, None


DISPATCH_SUBCOMMANDS = ("order", "close", "audit")


def command_key(raw: str):
    """What a `## dispatch-check` command runs, for telling two layers' commands apart: for the engine's order check
    (`devenv_engine*` with `dispatch`, `dispatch_check.py`, or `-m dispatch_check`) `("dispatch_check", <its first
    order, close or audit word>)`, the interpreter and the other arguments aside; for any other command its argument
    list. None when the line does not split (run_checks then refuses it)."""
    try:
        argv = shlex.split(raw)
    except ValueError:
        return None
    for i, word in enumerate(argv):
        base = os.path.basename(word).lower()
        rest = None
        if base.startswith("devenv_engine"):
            j = i + 1
            while j < len(argv) and argv[j].startswith("-"):
                j += 1
            if argv[j:j + 1] == ["dispatch"]:
                rest = argv[j + 1:]
        elif base in ("dispatch_check.py", "dispatch_check"):
            rest = argv[i + 1:]
        if rest is not None:
            sub = next((w for w in rest if w in DISPATCH_SUBCOMMANDS), None)
            return ("dispatch_check", sub) if sub else ("dispatch_check",) + tuple(rest)
    return tuple(argv)


def run_checks(commands, order: Path, top: Path, advice: list | None = None) -> str | None:
    """Runs each command (split like a POSIX shell line, no shell) with the order path as its last argument in the
    project toplevel, within CHECK_SECONDS for all of them. The refusal reason, or None when every one exits 0; the
    `WARNING:` lines of a command that exits 0 are added to `advice` when it is given."""
    deadline = STARTED + CHECK_SECONDS  # Claude Code lets a call through when the hook itself times out
    for layer, path, raw in commands:
        where = f"`## {DISPATCH_SECTION}` of the {layer} layer ({path})"
        try:
            argv = shlex.split(raw)
            if not argv:
                raise ValueError("the command is empty")
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(argv, CHECK_SECONDS)
            proc = subprocess.run(argv + [str(order)], cwd=str(top), stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=left)
        except subprocess.TimeoutExpired:
            return (f"[devenv] Denied: could not run the order check `{raw}` from {where}: no exit within "
                    f"{CHECK_SECONDS} s. A check that does not finish does not pass.")
        except (OSError, ValueError) as exc:
            return (f"[devenv] Denied: could not run the order check `{raw}` from {where} ({type(exc).__name__}: "
                    f"{exc}). A configured check that cannot run does not pass; fix the command.")
        if proc.returncode != 0:
            text = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
            shown = [ln.strip()[:200] for ln in text.split("\n") if ln.strip()
                     and not any(unicodedata.category(c) in ("Cc", "Cf") for c in ln.strip())][:CHECK_LINES]
            return (f"[devenv] Denied: the order check `{raw}` from {where} exited {proc.returncode} for {order}: "
                    f"{' / '.join(shown) or '(no output)'}. Fix the order, then call again.")
        if advice is not None:
            text = proc.stdout.decode("utf-8", errors="replace")
            for ln in text.split("\n"):
                ln = ln[:-1] if ln.endswith("\r") else ln
                if (ln in GRADE_WARNINGS or any(p.fullmatch(ln) for p in PATTERN_LINES)) \
                        and ln[:ADVICE_CHARS] not in advice:
                    advice.append(ln[:ADVICE_CHARS])
    return None


def advise(out, advice: list):
    """`out` with the warning lines added as PreToolUse `additionalContext`; a refusal (or no line) is left as it is."""
    if not advice or (out or {}).get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
        return out
    spec = {"hookEventName": "PreToolUse", "additionalContext": "\n".join(advice[:ADVICE_LINES])}
    return dict(out or {}, hookSpecificOutput=spec)


def call_note(data: dict, prompt, claude: Path) -> list:
    """[CALL_NOTE] for a main session's prompt over CALL_CHARS that names an order file where lean mode is on (or cannot
    be read), else []. Any error gives []: main() turns an error into a refusal, and a note never stops a call."""
    try:
        if data.get("agent_id") or len(prompt) <= CALL_CHARS or not any(field_values(prompt, ORDER_FIELD)):
            return []
        session = data.get("session_id")
        lean = load_sibling("devenv_state").lean_status(data.get("cwd"), session if isinstance(session, str) else None,
                                                        root=claude / "state", strict=True)
        return [] if lean["on"] is False else [CALL_NOTE.format(n=len(prompt), limit=CALL_CHARS)]
    except Exception:
        return []


def second_judgment_problem(kind: str, prompt, claude: Path, cwd: Path) -> str | None:
    """Rule 6: the refusal reason when this call is the second judgment of a unit (a second-judgment type, or a
    `Verdict file:` whose review key (review_rounds.key_of) ends in review_rounds.JUDGE_SUFFIX) and its type is not
    the lane `rules_layer.py second-judgment` prints for `cwd`, or that lane cannot be read; None for any other call,
    which reads no lane. Raises Skip for output the command never prints."""
    rules = load_sibling("rules_layer")
    verdicts = field_values(prompt, VERDICT_FIELD)
    rr = load_sibling("review_rounds") if verdicts else None
    named = [v for v in verdicts if rr.key_of(Path(Path(v).name.casefold())).endswith(rr.JUDGE_SUFFIX)]
    typed = kind.casefold() in {lane.casefold() for lane in rules.SECOND_JUDGMENT_LANES}
    if not typed and not named:
        return None
    if typed and (len(verdicts) != 1 or len(named) != 1):
        found = "none" if not verdicts else (f"{len(verdicts)} lines" if len(verdicts) > 1 else f"`{verdicts[0]}`")
        return (f"[devenv] Denied: subagent_type {kind} is a second-judgment type and is called with exactly one "
                f"prompt line `{VERDICT_FIELD}: <path>` whose review key ends in `-judge` (for example `<name>-judge-verdict.md`, rounds `.r<N>` too), so the gate reserves "
                f"the round the round ledger records; this call has {found}. Add the line.")
    why = (f"subagent_type {kind} is a second-judgment type" if typed else
           f"its `{VERDICT_FIELD}:` names a second-judgment verdict file ({Path(named[0]).name})")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = rules.main(["second-judgment", str(cwd), "--home", str(claude.parent)])
    if code == rules.EXIT_CONFIG:
        line = next((ln for ln in err.getvalue().splitlines() if ln.startswith("second-judgment: ")), "exit 3")
        return (f"[devenv] Denied: this call is the second judgment of a unit ({why}), and the second-judgment lane "
                f"of {cwd} cannot be read: {line}. The second judgment does not fall back to the default lane. The "
                f"project's lane is set by the user in the `## second-judgment` section of the project layer and this "
                f"session does not edit that section: show this reason to the user and stop the second judgment; if "
                f"the setting needs a change, tell the user why and let the user make it.")
    parts = out.getvalue().split()
    if code != 0 or len(parts) != 3 or parts[0] != "lane:" or parts[2] not in ("(engine)", "(project)"):
        raise Skip(f"second-judgment lane unreadable for {cwd} (exit {code})")
    outside = parts[1] == rules.SECOND_JUDGMENT_OUTSIDE  # no Agent call is that lane, whatever its type is named
    if kind.casefold() == parts[1].casefold() and not outside:
        return None
    return (f"[devenv] Denied: this call is the second judgment of a unit ({why}); the second-judgment lane here is "
            f"{parts[1]} {parts[2]}, as `rules_layer.py second-judgment` prints it for {cwd}, and this call's "
            f"subagent_type is {kind}. The project's lane is set by the user in the `## second-judgment` section of "
            f"the project layer and this session does not edit that section: run the second judgment as {parts[1]}, "
            f"or if it cannot run so (its model is not available, for one), show this reason to the user and stop "
            f"the second judgment; if the setting needs a change, tell the user why and let the user make it."
            + (" " + OUTSIDE_JUDGE_NOTE if outside else ""))


def exempt_problem(top: Path, key: str, rnd: int) -> str | None:
    """None when review_exempt.py check (with --require-key-in-question) exempts this round, else its reason."""
    ex = load_sibling("review_exempt")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ex.main(["check", str(top), "--key", key, "--round", str(rnd), "--require-key-in-question"],
                       account_home=ACCOUNT_HOME)
    return None if code == 0 else (err.getvalue().strip().replace("\n", " ") or f"exit {code}") + f" (exit {code})"


def review_problem(prompt, claude: Path, cwd: Path, notices: list, session: str = "-",
                   advice: list | None = None, data: dict | None = None) -> str | None:
    """The refusal reason for a review round (a prompt with a `Verdict file:` line), or None. Outside a git
    repository the ledger has no place: the round is not counted and `notices` gets one line. `advice` gets the note
    of round_problem; `data` is the hook's input, which names the call (review_rounds.call_ref). Raises Skip when the
    round ledger or the paths cannot be read."""
    verdicts = field_values(prompt, VERDICT_FIELD)
    if not verdicts:
        return None
    if len(verdicts) != 1:
        return (f"[devenv] Denied: the prompt has {len(verdicts)} `{VERDICT_FIELD}:` lines; one review round writes "
                f"one verdict file.")
    rr = load_sibling("review_rounds")
    path = Path(verdicts[0]).expanduser()
    path = path if path.is_absolute() else cwd / path
    key = rr.key_of(path)
    if not verdicts[0] or not rr.KEY_RE.fullmatch(key):
        return (f"[devenv] Denied: the verdict file `{verdicts[0]}` does not name a review key (letters, digits and "
                f"._:/@+-, at most 200 characters, from the file name without .md and -verdict or -verdict.r<N>).")
    if any(c in str(path) for c in "\t\r\n"):
        return (f"[devenv] Denied: the verdict file path {str(path)!r} holds a tab or a line break; the running "
                f"rounds file keeps one path per cell. Use a path without them.")
    if load_sibling("rules_layer").git_layers(cwd)[0] is None:
        notices.append(f"[devenv] Agent gate: {cwd} is not in a git repository, so the review round ledger has no "
                       f"place there and the rounds of {key} are not counted.")
        return None
    try:
        state_top, state = rr.state_location(cwd)
        with rr.locked_ledger(state, state_top) as (_, rows):  # judged and reserved under the ledger's lock
            return coded("verdict-unrecorded",
                         round_problem(rr, rows, state, state_top, key, path, claude, cwd, session, advice,
                                       rr.call_ref(data or {})))
    except rr.Stop as exc:
        raise Skip(f"review round ledger: {exc.reason}")


def cap_problem(own: list, cap: int, top: Path, key: str, session) -> str | None:
    """The cap rule of round_problem (also review_rounds.py's for a second judgment on the outside review tool): with
    `own` the recorded rows of `key`, the next round past the cap (one confirmation round after a round that reached it
    with H above 0) needs the user's exemption for that round (exempt_problem); the reason without the `[devenv]
    Denied:` lead, or None."""
    done = len(own)
    last_h = max(own, key=lambda r: r[1])[2] if own else 0
    if done > cap or (done == cap and last_h == 0):
        confirmed = any(r[1] == cap + 1 for r in own) and any(r[1] == cap and r[2] > 0 for r in own)
        why = exempt_problem(top, key, done + 1)
        if why is not None:
            n, label = done + 1, f"Run round {done + 1} once"
            sid = session if session and session != "-" else "<session id>"
            repo = load_sibling("rules_layer").repository_key(top) or "<absolute path of the main worktree>"
            record = (f"<python> ~/.claude/scripts/devenv_engine.py exempt-record {shlex.quote(str(top))} --key "
                      f"{shlex.quote(key)} --round {n} --quote \"{label}\" --session {sid} --require-key-in-question")
            return (f"review target {key} has used its {cap} review round{'s' if cap != 1 else ''}"
                    f"{' and its confirmation round' if confirmed else ''} (`## review-rounds`); round {n} runs "
                    f"only with the user's exemption for that round, and the exempt check says: {why}. To get the "
                    f"exemption: ask the user in a question dialog "
                    f"(AskUserQuestion) whose question names `{key}` and `round {n}`, first option labeled exactly "
                    f"`{label}`; only on that answer run `{record}`, then call again; otherwise stop at the cap and "
                    f"list the open findings (the same steps as the user-invoked /devenv:cycle section \"Review "
                    f"rounds past the cap\"; it is not a skill to call). Only an answer in that dialog that is "
                    f"exactly the label counts: a sentence typed in the conversation, or any other answer, does not "
                    f"count. Without the dialog, the user may raise the cap by hand in `## review-rounds` of the user "
                    f"layer file: with the one line `{repo}: rounds <n>` (1 to 10) for the repository whose main "
                    f"worktree is that folder, or with `rounds:` (1 to 10) for every repository without such a line. "
                    f"Rounds up to that number need no exemption, unless the project layer's `rounds:` is lower, "
                    f"which is then the cap; this session does not edit that section.")
    return None


def round_problem(rr, rows, state, state_top, key, path, claude, cwd, session, advice=None, call="") -> str | None:
    """review_problem's judgement under the ledger's lock: an unrecorded verdict, a reserved round of the key whose
    verdict was written but not recorded, the cap (one confirmation round after a round that reached it with H above
    0), then a round of the same key that is still running, unless its call never started a lane
    (review_rounds.never_started). A call that passes reserves its round (review_rounds RUNNING_NAME) with `call`, the
    review_rounds.call_ref of the call, after the session; a structure key's call that passes while a round of its unit
    (`<unit>`, `<unit>-goal`, `<unit>-judge`) still holds adds STRUCTURE_NOTE for the first such round to `advice`,
    judging nothing."""
    entry = "<python> ~/.claude/scripts/devenv_engine.py review record"
    try:
        digest = rr.file_digest(path)
    except OSError as exc:
        raise Skip(f"verdict file unreadable: {path} ({type(exc).__name__})")
    if digest != "-" and digest not in {r[5] for r in rows if r[0] == key}:
        return (f"[devenv] Denied: the verdict file {path} is not recorded in the review round ledger, so the "
                f"rounds of {key} cannot be counted. Record it first: `{entry} {cwd} {path}`, then call again.")
    own = [r for r in rows if r[0] == key]
    done = len(own)
    _, top, layers = layer_files(claude, cwd)
    # read before the reservations: one past the cap never lapses
    cap, _ = rr.rounds_cap(layers[0][1], layers[1][1], cwd)
    running_file = state / rr.RUNNING_NAME
    lost = (f"write a new verdict with different bytes to that file and record it (it counts as a round), or ask the "
            f"user to delete {running_file} by hand.")
    now = int(time.time())
    live = rr.live_running(rr.read_running(state, state_top), rows, now, cap)
    written = next((r for r, changed in live if r[0] == key and changed), None)
    if written is not None:
        try:
            gone = rr.file_digest(Path(written[2])) == "-"  # written and absent now: it existed when reserved
        except OSError:
            gone = False
        if gone:
            return (f"[devenv] Denied: round {written[1]} of review target {key} was reserved with a verdict file "
                    f"{written[2]} that is gone now, so there is nothing to record. Ask the user to delete "
                    f"{running_file} by hand to clear the round; never write a verdict yourself to clear it. If the "
                    f"verdict file comes back, record it first: `{entry} {cwd} {written[2]}`, then call again.")
        return (f"[devenv] Denied: round {written[1]} of review target {key} wrote its verdict file {written[2]} but "
                f"is not recorded; record it first: `{entry} {cwd} {written[2]}`, then call again. If that verdict is "
                f"lost, {lost}")
    # the structure gate: before the exemption and the reservation, so its unit opens no round and reserves none
    why = rr.gate_problem(rows, state, top, key, path.parent, lambda k, r: exempt_problem(top, k, r), True)
    if why:
        return coded("structure-gate", f"[devenv] Denied: {why}")
    why = cap_problem(own, cap, top, key, session)
    if why:
        return coded("round-cap", f"[devenv] Denied: {why}")
    mine = next((r for r, _ in live if r[0] == key), None)
    if mine is not None and rr.never_started(mine):
        live, mine = [(r, changed) for r, changed in live if r is not mine], None
    if mine is not None:
        until = time.strftime("%H:%M UTC", time.gmtime(mine[5] + rr.RESERVE_SECONDS))
        lapse = (f"It lapses when that round is recorded, or at {until} while its verdict file is unchanged."
                 if mine[1] <= cap else
                 f"Past the cap it does not lapse with time: record its verdict; if the verdict is lost, {lost} "
                 f"A round that never ran is cleared only by the user deleting that file; never write a verdict "
                 f"yourself to clear it.") + WAKE_LANE
        if key.endswith(rr.STRUCTURE_ENDING):
            # a lane whose start is not after a row of the unit can never record this round; a refusal for a start
            # marker that cannot be read, or a changed-while refusal, may pass on a later try, so neither is named
            lapse += (" Only if that round's lane had its structure verdict refused by the N check as first started "
                      "not after a row of the unit: that lane can never record it, "
                      + ("so wait until the round lapses, or " if mine[1] <= cap else
                         "and past the cap the round does not lapse, so ")
                      + f"ask the user to delete {running_file} by hand (that clears the reserved rounds of every key: "
                        f"the user checks with the other sessions first); then dispatch a new lane under a new name.")
        return coded("round-running",
                f"[devenv] Denied: round {mine[1]} of review target {key} is running (called at "
                f"{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(mine[5]))} with verdict file {mine[2]}); one round "
                f"runs at a time. Wait for its verdict and record it, then call again. {lapse}")
    rr.write_running(state, state_top, [r for r, _ in live] + [(key, done + 1, str(path), digest, session + call, now)])
    if advice is not None and key.endswith(rr.STRUCTURE_ENDING):
        unit = rr.unit_state([], key)["unit"]  # as the N check reads it
        held = next((r for r, _ in live if r[0] in (unit, unit + "-goal", unit + "-judge")), None)
        if held is not None:
            advice.insert(0, STRUCTURE_NOTE.format(held[0], held[1]))  # first: advise keeps ADVICE_LINES lines
    return None


def prompt_problem(prompt, claude: Path, cwd: Path, notices: list, session=None, subagent=False,
                   advice: list | None = None, data: dict | None = None) -> str | None:
    """The refusal reason from the order check (`## dispatch-check`) or the review round count, or None. The round
    is judged last, so the round it reserves belongs to a call that goes ahead. `advice` collects the warning lines
    of the order checks and the note of a structure review (round_problem); `data` is the hook's input."""
    session = session if isinstance(session, str) and SESSION_KEY.fullmatch(session) else "-"
    return (coded("order-check", order_problem(prompt, claude, cwd, subagent, advice))
            or coded("order-seal", seal_problem(prompt, claude, cwd))
            or coded("verdict-line", review_problem(prompt, claude, cwd, notices, session, advice, data)))


def named_orders(orders, cwd: Path) -> list:
    """Every `Order file:` value, made absolute from the cwd after `~` (os.path.expanduser: an unknown user is kept),
    whose name ends in `-order.md` with the case folded."""
    return [p for p in (Path(cwd, os.path.expanduser(v)) for v in orders) if p.name.casefold().endswith("-order.md")]


def seal_problem(prompt, claude: Path, cwd: Path) -> str | None:
    """closepre D1, judged after the order checks (order_problem), so a `dispatch order` command there seals first:
    the refusal reason for an order of named_orders, from a cwd inside a git repository, that sits directly in an area
    folder of its repository's records_root (`<records_root>/<area>/<name>-order.md`, read by dispatch_check.Order
    with the home the other engine calls get) and has no seal file (dispatch_check.seal_dir / `<name>.json`), else
    None. Only the file's presence counts; the order check and the close judge the seal itself. An order elsewhere, or
    one Order cannot read (records_root does not resolve, the file cannot be read), is not judged. An order check
    module that cannot be loaded raises (the call is refused as one the gate cannot judge)."""
    named = named_orders(field_values(prompt, ORDER_FIELD), cwd)
    if not named or load_sibling("rules_layer").git_layers(cwd)[0] is None:
        return None
    dc = load_sibling("dispatch_check")
    for order in named:
        try:
            o = dc.Order(order, claude.parent)
        except dc.Stop:
            continue
        if order.resolve().parent.parent != o.records.resolve():
            continue
        seal = dc.seal_dir(o) / f"{order.name[:-len(dc.ORDER_SUFFIX)]}.json"
        if not seal.is_file():
            return (f"[devenv] Denied: the order {order} has no seal ({seal}), and its close fails without one. Run "
                    f"`{dc.ENTRY} dispatch order {order}` first (`--dry-run` writes no seal), then call again.")
    return None


def listed_as_on_disk(real: Path) -> bool:
    """ordfile V3: True when every name of the resolved path `real` below its root is an entry of its folder's
    listing (os.listdir) written the same way or, failing that, the one entry equal to it once both are NFC (a name
    the disk keeps decomposed). A folder that cannot be listed for lack of permission is not compared (its name cannot
    be told from an alias); any other listing error raises OSError."""
    for part in [real, *real.parents][:-1]:
        try:
            entries = os.listdir(part.parent)
        except PermissionError:
            continue
        if part.name in entries:
            continue
        name = unicodedata.normalize("NFC", part.name)
        if sum(unicodedata.normalize("NFC", e) == name for e in entries) != 1:
            return False
    return True


def value_problem(orders, cwd: Path) -> str | None:
    """u2b G1, ordfile (user decision a): the refusal reason for the first `Order file:` value (as field_values gives
    it) that holds `-order.md` in any case and does not name, made into a path as named_orders makes it, an order file
    on disk: a name that ends in `-order.md` (case folded), a regular file (a link followed) that can be read, every
    name of its resolved path as listed_as_on_disk reads it. Else None. A value without `-order.md` is not judged
    here. The value itself, not its resolved path, is what the later checks get."""
    for value in orders:
        if ORDER_ENDING not in value.casefold():
            continue
        path = Path(cwd, os.path.expanduser(value))
        try:
            if not path.name.casefold().endswith(ORDER_ENDING) or not path.is_file():
                why = "no order file is there"
            elif not listed_as_on_disk(path.resolve(strict=True)):
                why = "a name on it is not written as the disk lists it (another case or spelling)"
            else:
                with path.open("rb"):
                    continue
        except OSError:
            why = "the file or a folder on its path cannot be read"
        return (f"[devenv] Denied: `{ORDER_FIELD}: {value}` is not one path that ends in `{ORDER_ENDING}` of an "
                f"order file on disk: {why}. The gate reads the order from that line, so write on it only the path "
                f"of the order file, each name as the disk lists it, with nothing before or after it, then call "
                f"again.")
    return None


def order_problem(prompt, claude: Path, cwd: Path, subagent=False, advice: list | None = None) -> str | None:
    orders = field_values(prompt, ORDER_FIELD)
    if not orders:
        return None
    # first: a value that cannot be trusted runs no structure, seal or command check
    bad = coded("order-path", value_problem(orders, cwd))
    if bad:
        return bad
    named = named_orders(orders, cwd)
    if named and load_sibling("rules_layer").git_layers(cwd)[0] is not None:
        # the structure gate, also where `## dispatch-check` holds no command: the order's name is its unit, judged
        # even when that unit has a closed marker; one refused order refuses the call
        rr = load_sibling("review_rounds")
        try:
            state_top, state = rr.state_location(cwd)
            rows = rr.read_rows(state / rr.LEDGER_NAME, state_top)
        except rr.Stop as exc:
            raise Skip(f"review round ledger: {exc.reason}")
        top = layer_files(claude, cwd)[1]
        for order in named:
            why = rr.gate_problem(rows, state, top, order.name[:-len("-order.md")], order.parent,
                                  lambda k, r: exempt_problem(top, k, r), False)
            if why:
                return coded("structure-gate", f"[devenv] Denied: {why}")
    rules, top, layers = layer_files(claude, cwd)
    commands = dispatch_commands(rules, layers)
    if not commands:
        return None
    if subagent:
        return subagent_refusal(f"its prompt has an `{ORDER_FIELD}:` line")
    if len(orders) != 1:
        return coded("order-line",
                f"[devenv] Denied: the prompt has {len(orders)} `{ORDER_FIELD}:` lines; an order check reads one "
                f"order.")
    order = Path(orders[0])
    if not orders[0] or not order.is_absolute():
        return coded("order-path",
                f"[devenv] Denied: `{ORDER_FIELD}: {orders[0]}` is not an absolute path; the order check is given "
                f"the order's absolute path.")
    if not order.is_file():
        return coded("order-path",
                     f"[devenv] Denied: `{ORDER_FIELD}: {orders[0]}` is not a file; write the order before dispatching "
                     f"it.")
    return run_checks(commands, order, top, advice)


def message_problem(data: dict, claude: Path) -> str | None:
    """Rule 7: the refusal reason for the main session's SendMessage to a lane whose newest line in the lane record
    (LANES_NAME, written by record_lane) names a unit the structure gate (review_rounds.gate_problem) refuses, else
    None. Everything it cannot judge passes: a subagent's message (before any file is read), a gate that is off or
    cannot be read, `## project-off`, a shutdown request (an object, or JSON text of one), an empty message, a
    recipient with no line, a newest line that is not a record line or names no target, a cwd outside a git
    repository, and any error. The recipient is `to` without a trailing ` [ref]` and spaces, case kept; an agent id
    `a<name>-<16 hex digits>` is read as that name."""
    try:
        if data.get("agent_id"):
            return None
        tool_input = data.get("tool_input")
        if not gate_on(claude) or not isinstance(tool_input, dict) or project_off(data, claude) is not None:
            return None
        message, to = tool_input.get("message"), tool_input.get("to")
        if message is None or (isinstance(message, str) and not message.strip()):
            return None
        shaped = message
        if isinstance(message, str):
            try:
                shaped = json.loads(message)
            except (ValueError, RecursionError):
                shaped = None  # plain text
        if isinstance(shaped, dict) and shaped.get("type") == "shutdown_request":
            return None
        if not isinstance(to, str) or not to.strip():
            return None
        to = re.sub(r"\s+\[[^\[\]]*\]\Z", "", to.strip()).strip()
        ident = re.fullmatch(r"a(.+)-[0-9a-f]{16}", to)
        to = ident.group(1) if ident else to
        cwd = data.get("cwd")
        cwd = (Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else Path.cwd()).resolve()
        if load_sibling("rules_layer").git_layers(cwd)[0] is None:
            return None
        rr = load_sibling("review_rounds")
        state_top, state = rr.state_location(cwd)
        try:
            fd = rr.open_nofollow(state / LANES_NAME, os.O_RDONLY, state_top)
        except FileNotFoundError:
            return None
        # Deliberate shortcut: the whole record is read on each message; past 1 MiB, read only its end instead.
        with os.fdopen(fd, "rb") as fh:
            data_lines = fh.read().split(b"\n")
        newest = None
        for raw in data_lines:
            try:
                cells = raw.decode("utf-8").split("\t")
            except UnicodeDecodeError:
                continue  # a broken line: left out, the others still count
            if cells[0] == to:
                newest = cells
        if newest is None or len(newest) < 2 or not rr.UTC_RE.fullmatch(newest[1]):
            return None
        targets = []
        for cell in newest[2:]:
            kind, sep, value = cell.partition("=")
            if not sep or kind not in ("order", "verdict") or not Path(value).is_absolute():
                return None  # not a record line; the lines before it are not read
            path = Path(value)
            if kind == "order":
                targets.append((path.name[:-len("-order.md")], path.parent, False))
            elif rr.KEY_RE.fullmatch(rr.key_of(path)):
                targets.append((rr.key_of(path), path.parent, True))
        if not targets:
            return None
        rows = rr.read_rows(state / rr.LEDGER_NAME, state_top)
        top = layer_files(claude, cwd)[1]
        for key, area, closed_passes in targets:
            why = rr.gate_problem(rows, state, top, key, area, lambda k, r: exempt_problem(top, k, r), closed_passes)
            if why:
                return f"[devenv] Denied: this message goes to the lane `{to}`, started for {key}: {why}"
        data["devenv_judged"] = True  # every target was compared
        return None
    except Exception:  # a message the gate cannot judge goes ahead
        return None


def subagent_refusal(why: str) -> str:
    return coded("subagent-order",
            f"[devenv] Denied: a subagent does not dispatch orders: this call comes from a subagent (its input "
            f"carries agent_id) and {why} while `## {DISPATCH_SECTION}` holds a command here. Only the main session "
            f"dispatches an order; say in your return what should be dispatched.")


def required_line(kind: str, found: dict, reference, ad, key=LINE_KEY) -> str | None:
    """The label of the prompt line the definition asks for (`devenv-requires-line: <label>`, or the `key` given), or
    None. A placed tier is read from the placed file, so another definition of that name cannot drop the key."""
    if reference is not None:
        fields = reference[2]
    elif found.get("found") and found.get("path"):
        try:
            fields = ad.frontmatter(Path(found["path"]))
        except Exception as exc:  # resolve() read it a moment ago; a file that changed since cannot be judged
            raise Skip(f"definition of {kind} unreadable: {found['path']} ({type(exc).__name__})")
    else:
        return None
    label = fields.get(key)
    return label.strip() if isinstance(label, str) and label.strip() else None


def line_problem(prompt, kind: str, label: str, where) -> str | None:
    values = field_values(prompt, label)
    if len(values) == 1 and CRITERION.match(values[0]):
        return None
    found = "none" if not values else (f"{len(values)} lines" if len(values) > 1 else f"`{values[0]}`")
    return (f"[devenv] Denied: subagent_type {kind} is called with one prompt line `- {label}: <number>` naming the "
            f"criterion that sends the work to it ({where} sets `{LINE_KEY}: {label}`); this call has {found}. "
            f"Add the line, or use the default type.")


def order_line_problem(prompt, kind: str, where, value: str, claude: Path, cwd: Path, subagent: bool) -> str | None:
    """Rule 3b for `devenv-requires-order-line`: None where `## dispatch-check` holds no command for this cwd."""
    if value != ORDER_FIELD:
        raise Skip(f"{where} sets `{ORDER_KEY}: {value}`; the only value it takes is `{ORDER_FIELD}`")
    rules, _, layers = layer_files(claude, cwd)
    if not dispatch_commands(rules, layers):
        return None
    if subagent:
        return subagent_refusal(f"subagent_type {kind} asks for an `{ORDER_FIELD}:` line ({where} sets "
                                f"`{ORDER_KEY}: {ORDER_FIELD}`)")
    values = field_values(prompt, ORDER_FIELD)
    if len(values) == 1 and values[0] and Path(values[0]).is_absolute():
        return None
    found = "none" if not values else (f"{len(values)} lines" if len(values) > 1 else f"`{values[0]}`")
    return (f"[devenv] Denied: subagent_type {kind} is called with one prompt line `- {ORDER_FIELD}: <absolute path>` "
            f"naming its order while `## {DISPATCH_SECTION}` holds a command here ({where} sets `{ORDER_KEY}: "
            f"{ORDER_FIELD}`); this call has {found}. Add the line; the order check then runs on that file.")


def decide(data: dict, claude: Path):
    """The hook output for one PreToolUse input, or None. Raises Skip (or any error) when the call cannot be
    judged; main() turns that into a refusal."""
    tool = data.get("tool_name")
    if isinstance(tool, str) and tool not in TOOLS:
        return None
    if tool == MESSAGE_TOOL:  # rule 7 only; what it cannot judge passes
        problem = coded("structure-gate", message_problem(data, claude))
        return deny(problem) if problem else None
    if not gate_on(claude):
        return None
    if tool not in TOOLS:
        raise Skip("the input names no tool")
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise Skip("tool_input is not an object")
    repo = project_off(data, claude)
    if repo is not None:
        return off_notice(data, claude, repo)
    data["devenv_judged"] = True  # from here a rule lets the call through or refuses it
    kind = tool_input.get("subagent_type")
    kind = kind.strip() if isinstance(kind, str) and kind.strip() else DEFAULT_TYPE
    cwd = data.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else Path.cwd()
    lane_problem = coded("judge-lane",
                         second_judgment_problem(kind, tool_input.get("prompt"), claude, cwd.resolve()))
    if lane_problem:
        return deny(lane_problem)
    verdicts = field_values(tool_input.get("prompt"), VERDICT_FIELD)
    rr = load_sibling("review_rounds") if verdicts else None
    structure = [v for v in verdicts if v and rr.key_of(Path(v)).endswith(rr.STRUCTURE_ENDING)]
    if structure and not review_type(kind, claude, cwd.resolve()):
        return deny(coded("structure-type",
                    f"[devenv] Denied: `{VERDICT_FIELD}: {structure[0]}` names a structure verdict, and subagent_type "
                    f"{kind} is not a review type: a structure review goes to a type whose definition's `## Return` "
                    f"asks for a `{VERDICT_FIELD}: <path>` line (a review or judge type). Dispatch it to such a type."))
    if kind.casefold() == FORK:  # Claude Code ignores the case of a type name
        lines = tool_input.get("prompt").splitlines() if isinstance(tool_input.get("prompt"), str) else []
        if not any(ln.strip() == FORK_LINE for ln in lines):
            return deny(coded("fork-line",
                        f"[devenv] Denied: a fork inherits the whole conversation and the session's model; it is "
                        f"used only when the conversation itself is the input, with one prompt line `{FORK_LINE}`. "
                        f"Add the line, or call a type with its own model and effort."))
    if kind.casefold() == FORK or kind.casefold() in EXEMPT:
        # the exemption covers model and effort (and so the pins and the name); rounds and order checks still hold
        notices, advice = [], []
        problem = prompt_problem(tool_input.get("prompt"), claude, cwd.resolve(), notices, data.get("session_id"),
                                 bool(data.get("agent_id")), advice, data)
        out = deny(problem) if problem else None
        out = dict(out or {}, systemMessage="\n".join(notices)) if notices else out
        if ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision") != "deny":
            record_lane(tool_input.get("name"), tool_input.get("prompt"), cwd.resolve())
        return advise(out, advice)
    forced = forced_model()
    given = {k: tool_input.get(k) for k in ("model", "effort")}
    missing = [k for k, v in given.items() if (not isinstance(v, str) or not v.strip())
               and not (k == "model" and forced is not None)]
    if missing:
        names = " and ".join(f"`{k}`" for k in missing)
        if forced is not None:
            return deny(coded("model-effort",
                        f"[devenv] Denied: this Agent call (subagent_type {kind}) does not name `effort`. With "
                        f"CLAUDE_CODE_SUBAGENT_MODEL_FORCE on, Claude Code sets the model and a call names the "
                        f"effort, the value the type's definition pins when it has one."))
        return deny(coded("model-effort",
                    f"[devenv] Denied: this Agent call (subagent_type {kind}) does not name {names}. Every Agent "
                    f"call names a model and an effort, the values the type's definition pins when it has them. "
                    f"Exempt: statusline-setup and fork."))
    ad = load_sibling("agent_def")
    found, code = ad.resolve(kind, ad.local_definitions(cwd.resolve(), claude), claude, {})
    if code in (ad.BROKEN, ad.RECORD):
        raise Skip(f"definition of {kind} unreadable: {found.get('reason')}")
    warn, reference, notices, advice, naming_off = None, None, [], [], None
    if found.get("found"):
        reference = placed_reference(kind, claude, ad)
        if reference is not None and Path(found["path"]).resolve() != reference[0].resolve() \
                and any(found.get(k) != reference[1].get(k) for k in ("model", "effort")):
            # another definition of a placed name hides it with other or no pins: judge on what was placed
            warn = (f"[devenv] Agent gate: {found['path']} hides the definition the baseline placed for {kind} "
                    f"({reference[0]}); this call is judged on the placed pins.")
            found = dict(found, path=str(reference[0]), **{k: reference[1].get(k) for k in ("model", "effort")})
    pins = pinned_values(found) if found.get("found") else {"model": None, "effort": None}
    both = bool(pins["model"] and pins["effort"])  # the definition pins both (rule 3c), before FORCE replaces the model
    if forced is not None:  # the definition's model is ignored: the forced one (or the main model, unknown) runs
        pins["model"] = forced or None
    bad = []
    if pins["model"] and forced is None and not model_matches(pins["model"], given["model"]):
        bad.append("model")
    if pins["effort"] and pins["effort"].lower() != given["effort"].strip().lower():
        bad.append("effort")
    if bad:
        shown = " and ".join(f"{k} {found.get(k)}" for k in ("model", "effort") if isinstance(found.get(k), str))
        out = deny(coded("pins",
                   f"[devenv] Denied: subagent_type {kind} pins {shown} in {found.get('path')}; this call gives "
                   f"model {given['model'] or '(set by Claude Code)'}, effort {given['effort']}. Call it with the pinned "
                   f"values, or use another "
                   f"type."))
    else:
        name = tool_input.get("name")
        problem = coded("name", name_problem(name, kind, pins, found.get("path"), forced))
        if not problem and both and forced != "" and (name is None or (isinstance(name, str) and not name.strip())):
            if not MODEL_TOKEN_RE.fullmatch(model_alias(pins["model"])):  # rule 3c cannot hold it: say so once
                naming_off = naming_off_notice(data, claude, cwd.resolve(), pins["model"])
            else:
                # rule 3c: only a description off the rule lets `## naming` change the decision, so only then is it read
                off_rule = coded("description",
                                 description_problem(tool_input.get("description"), kind, pins, found.get("path")))
                if off_rule:
                    required, warns, problem = naming_rule(claude, cwd.resolve())
                    problem = coded("cannot-judge", problem)
                    notices += warns  # its warnings go to the user
                    if not problem and required:
                        problem = off_rule
        label = None if problem else required_line(kind, found, reference, ad)
        order_label = None if problem else required_line(kind, found, reference, ad, ORDER_KEY)
        where = reference[0] if reference is not None else found.get("path")
        subagent = bool(data.get("agent_id"))
        if order_label and subagent:  # the subagent reason first: adding a line would only be refused next
            problem = coded("order-line", order_line_problem(tool_input.get("prompt"), kind, where, order_label, claude,
                                                             cwd.resolve(), True))
        if label and not problem:
            problem = coded("required-line", line_problem(tool_input.get("prompt"), kind, label, where))
        if order_label and not problem:
            problem = coded("order-line", order_line_problem(tool_input.get("prompt"), kind, where, order_label, claude,
                                                             cwd.resolve(), subagent))
        problem = problem or prompt_problem(tool_input.get("prompt"), claude, cwd.resolve(), notices,
                                            data.get("session_id"), bool(data.get("agent_id")), advice, data)
        out = deny(problem) if problem else None
    if naming_off:  # every check is done (a Skip above leaves the output to cannot()): the line goes out with it
        tail = once_per_session(claude, NAMING_OFF_PARTS, data.get("session_id"), str(cwd.resolve()))
        if tail is not None:
            notices.append(f"{naming_off} {tail}")
    shown = [warn] if warn else []
    if shown or notices:
        out = dict(out or {}, systemMessage="\n".join(shown + notices))
    if ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision") != "deny":
        record_lane(tool_input.get("name"), tool_input.get("prompt"), cwd.resolve())
        advice += call_note(data, tool_input.get("prompt"), claude)
    return advise(out, advice)


def cannot(what: str, code: str = "cannot-judge") -> dict:
    return deny(coded(code,
                f"[devenv] Denied: the Agent gate cannot judge this call: {what}. Where the gate is on, a call it "
                f"cannot judge does not go ahead; fix the cause, or list this repository with agent-gate under "
                f"`## project-off` in ~/.claude/devenv.local.md."))


def note(data, out, root):
    """The usage line of a call this hook judged (usage_log.verdict)."""
    try:
        sys.stdout.flush()  # the answer leaves first: a record module that ends the process loses no refusal
        load_sibling("usage_log").verdict("hook_agent.py", data, out, root=root)
    except BaseException:  # a broken record module, even one that exits, never changes the answer
        pass


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    claude, root, data = Path.home() / ".claude", None, None  # data: note reads it even when the input was not read
    if args[:1] == ["--root"] and len(args) >= 2:
        claude, args = Path(args[1]), args[2:]
        root = claude / "state"
    bad_args = f"unknown arguments {args!r}" if args else None
    try:
        try:
            load_sibling("devenv_state").utf8_stdin()
            data = json.loads(sys.stdin.read())
        except (ValueError, UnicodeDecodeError, OSError):
            data = None
        tool = data.get("tool_name") if isinstance(data, dict) else None
        if isinstance(tool, str) and tool not in TOOLS:
            out = None  # another tool: never this gate's call
        elif bad_args or not isinstance(data, dict):
            # only a missing state file (or a gate that is off) lets a call it cannot read go ahead
            out = cannot(bad_args or "stdin is not a JSON object", "bad-input") if gate_on(claude) else None
        else:
            out = decide(data, claude)
    except NotOwn as exc:
        text = str(exc).replace("\n", " ")
        text = text.replace(TELL_USER, TELL_RETURN) if data.get("agent_id") else text
        out = deny(coded("layer-not-own", f"[devenv] Denied: {text}"))
    except Skip as exc:
        out = cannot(str(exc).replace("\n", " "))
    except Exception as exc:  # fail-closed where the gate is on: a defect stops the call and says what broke
        out = cannot(f"{type(exc).__name__}: {exc}".replace("\n", " "), "internal-error")
    if out is not None:
        # ASCII escapes: a character the stdout encoding cannot write (a lone surrogate from a file name, a narrow locale) must not end the hook and drop the decision
        print(json.dumps(out))
    note(data, out, root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
