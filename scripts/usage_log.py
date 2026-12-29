"""Usage record: one JSON line per run of an engine script, per call of a skill of this plugin and per call a hook of
REASONS judged. This docstring is the one definition of the format.

Place: <home>/.claude/state/usage/<YYYY-MM>.jsonl (the UTC month the line is written in; no rotation by size). Keys, in
this order and no others:

  ts          when the line was written, `YYYY-MM-DDTHH:MM:SSZ` (UTC)
  version     run_log.VERSION
  kind        `command`: a script was run. `skill`: a skill was called (hook_usage.py). `hook`: a hook judged a call
              (verdict)
  name        the script's file name, of a hook too; of a skill, the name of its folder under skills/
  mode        of a command, the subcommand, or the option that decides what the run does, as MODES below spells it. The
              value always comes from the tables, never from the arguments. A subcommand counts only in its place among
              the words that are neither an option nor right after an option written without `=` (which reads as its
              value); an option counts anywhere. null when nothing fits (an unknown word, an abbreviated option, a
              script without subcommands, and a subcommand right after an option that takes no value:
              `--verbose dev on`). handoff_state.py without one of its options is `handoff` (DEFAULT_MODES), its help
              and a wrong use too: their `exit` is 2.
              Of a skill, `typed` (the user typed it) or `model` (the model called it). A link command the user types
              (`/lean`) is `model`: its text makes the model call the skill.
              Of a hook, `block` (it refused the call or sent the reply or the stop back) or `pass` (it judged the
              call and let it through)
  exit        the exit code as a shell shows it (0 to 255); null when it is not known (an interrupt) and for a skill
              or a hook
  elapsed_ms  milliseconds from the call of the script's main to its end (the interpreter's start is not in it); null
              for a skill or a hook
  session_id  CLAUDE_CODE_SESSION_ID when it is a UUID, else null; of a skill or a hook, the hook input's session_id,
              likewise
  cwd         the folder the run started in; null when it cannot be read. Of a skill or a hook, the hook input's `cwd`;
              null when that is not a text
  caller      the engine script that started this run, when it says so (DEVENV_USAGE_CALLER) and MODES has that name;
              null for a skill or a hook
  reasons     of a `block`, the list of its reason codes, each once, from the hook's row in REASONS below; `uncoded`
              stands for a refusal without a code or with one the row does not have (a defect). `retry` says that
              the call came after a block, and is the only code of a `pass`. Of hook_context.py it is on every
              judged stop for which the harness gave `stop_hook_active` true, and on no other, after the reason codes
              of one that blocks. Of hook_return.py
              it is on a subagent's reply let through unread because `stop_hook_active` is true (both: after a block
              of this hook or of another one), and on a hand-back let through while the gate's marker of an earlier
              denial of the same agent in the same session is there, whatever its text. null for every other line.
              A line written before this key was added has no `reasons`: read it as null. One refusal is one line
              even with two codes: refusals are counted by lines, and the counts per code can add up to more

Arguments, output and error texts are never recorded, and of the environment only two values are: the session id when
it is a UUID, and `caller` when it is a name in MODES. Of the input of the skill hook and of the hooks that judge only
the session id (a UUID) and `cwd` are: the skill's name comes from the plugin's own folder list, and a refusal's text is
never read, only the codes the hook put on it.

A hook that judges calls verdict() once, after its answer is out. It writes `block` for every refusal, and `pass` only
when the hook marked its input as judged (`devenv_judged`): a call the hook does not judge (another tool, a check that
is off, a stop none of whose checks judged it) has no line, so the lines of a hook are the calls it judged and its
`block` lines the ones it refused. How often a hook refuses is counted over the lines without `retry`: a line with it is
a stop for which the harness gave `stop_hook_active` true, or a hand-back of an agent the gate had denied once before in
that session.

A line is written only while developer mode is on (devenv_state.dev_status, read when the line is written).
DEVENV_USAGE_LOG moves or stops the record: `off` writes nothing, an absolute path is the folder to write in (still
only in developer mode), any other value, an empty one too, writes nothing. When the usage folder or the month's file is
a link nothing is written; links above that folder are not looked at. A folder made here is 0700 and a file 0600 (what
exists keeps its mode). A line that cannot be written is dropped without a word: a record never changes what a script
prints or its exit code. record(root=DIR) (a hook's --root, of hook_agent.py the `state` folder in it: tests and replay)
reads developer mode in DIR and writes under DIR/usage; an absolute DEVENV_USAGE_LOG is not read then, `off` and the
other values still stop the record.

A record starts with its line break and has none at its end, so a record cut short (a full disk) never spoils the next
one. A reader skips empty lines (the first line is one) and lines that do not parse. The file ends without a line
break: a shell's `while read` misses the last record.

Limits:
- improve_find.py leaves no line: it writes nothing under ~/.claude, so it does not go through command().
- A run ended by a signal leaves no line, and a failure after main returned (standard output closed too early) is not
  in `exit`.
- The run that turns developer mode off leaves no line (the one that turns it on does).
- An order check that a hook starts as a process of its own, and an engine command that `dispatch_check.py close` runs
  as a closure condition, are recorded like a command a person ran (`caller` null).
  A main() that a hook or the doctor calls inside its own process leaves no line, because only the `__main__` line of
  a script calls command().
- scripts/test_runner.py sets DEVENV_USAGE_LOG=off for the test files. A test file run directly (python -m unittest)
  that starts a script with the real home can write to the real record.
- A typed skill is not recorded by a Claude Code that has no UserPromptExpansion event, nor when the input's
  `command_source` is missing or not `plugin`. A call by the model without the `devenv:` prefix is not recorded (a
  command of the user with that name sends the same input). A skill an agent definition preloads with `skills:` is not
  a call. A skill line is written before the call runs, so a call that is then refused is counted too.
- A hook that runs out of time or ends with an error leaves no line, and a hook without a row in REASONS leaves none
  yet.
- A `pass` with `retry` says that the call came after a block, not that it was put right: hook_return.py does not read
  the length and marks of a subagent's stop with `stop_hook_active` true, takes a report it denied once even when it
  comes again unchanged, and hook_context.py lets a stop pass after three lane blocks in one turn. The gate denies an agent
  once and its marker stays, so every later hand-back of that agent in the session is a `retry` too. A subagent's stop
  with `stop_hook_active` true has a line only when the agent's type can be found.
- A stop that comes again in the same turn without `stop_hook_active` true counts as a new judgement.
- A marker that cannot be read gives no `retry`. A call let through because a hook could not write its block count, its
  seal or its marker is a `pass` like any other.
- The two kinds of call one hook judges (Agent calls and messages in hook_agent.py, `stop` and `handback` in
  hook_return.py) are not told apart in a line.
"""
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Every script that is run as a command, with the values `mode` can take (empty: it has no subcommand). The first value
# that fits the arguments is taken, so a value of two words stands before its first word alone.
MODES = {
    "agent_def.py": (),
    "baseline_sync.py": ("--apply", "--decline", "--items", "--outside-lines"),
    "check_handoff.py": (),
    "context_budget.py": ("--selfcheck-settings", "--record", "--table", "--line"),
    "context_budget_check.py": (),
    "cross_critic.py": ("get", "detect", "recommend", "check", "set"),
    "cross_verify.py": ("resolve",),
    "cross_verify_run.py": ("call", "start", "open", "judge"),
    "devenv_state.py": ("lean on", "lean off", "lean status", "dev on", "dev off", "dev status"),
    "dispatch_check.py": ("order --dry-run", "order", "close --abandon", "close --dry-run", "close",
                          "merge --dry-run", "merge", "live record", "plan --role", "plan --dry-run", "plan",
                          "audit"),
    "doctor.py": ("dev on", "dev off", "dev status", "dev report", "init-project"),
    "handoff_state.py": ("--resume", "--append-history", "--carry"),
    "lane_ledger.py": ("add", "defer", "done", "drop", "baseline", "pending", "settle", "table", "check", "watch",
                       "return"),
    "next_step.py": (),
    "pair_loop.py": ("start",),
    "publish_check.py": (),
    "records.py": ("init", "add", "debt", "resolve", "check", "units"),
    "records_move.py": ("check", "apply"),
    "review_exempt.py": ("record", "check"),
    "review_rounds.py": ("record", "status"),
    "rules_layer.py": ("paths", "priority", "second-judgment", "lanes-for", "points", "init-project"),
    "run_detached.py": ("start", "status", "wait"),
    "run_report.py": (),
    "test_runner.py": (),
}
DEFAULT_MODES = {"handoff_state.py": "handoff"}  # what the script does without any of its options in MODES
# Every hook whose verdicts are recorded, with the reason codes it can refuse with. The hook puts them on the refusal
# where it judges; tests/test_hook_verdicts.py holds the hooks and this table together. `retry` is no reason to refuse:
# verdict() writes it from the hook's second mark (`devenv_retry`). `placed-listed` is a file of the user's
# baseline-skip list that changed in the session; `placed-record` is any other placed file (one that differs from the
# install record, a bundled agent definition or the entry script that moved from its seal, one only the bundle lists,
# one that changed while the list could not be read) or the devenv block of CLAUDE.md; `evidence` is every other
# evidence file.
REASONS = {
    "hook_agent.py": ("bad-input", "cannot-judge", "description", "fork-line", "internal-error", "judge-lane",
                      "layer-not-own", "model-effort", "name", "order-check", "order-line", "order-path",
                      "order-seal", "pins", "required-line", "round-cap", "round-running", "structure-gate",
                      "structure-type", "subagent-order", "verdict-line", "verdict-unrecorded"),
    "hook_context.py": ("close-line", "context", "evidence", "main-idle", "placed-listed", "placed-record", "retry",
                        "returned-lane", "table-end-line", "waiting-row"),
    "hook_return.py": ("chars", "evidence", "lines", "method", "peer-chars", "peer-lines", "pointer-chars",
                       "pointer-lines", "pointer-many", "pointer-path", "retry"),
}
UNCODED = "uncoded"  # written for a refusal without a code of its hook's row, so that no refusal is missing; a defect


def _sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_usage_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _mode(name, argv):
    placed = [word for before, word in zip(["", *argv], argv) if not word.startswith("-")
              and (not before.startswith("-") or "=" in before)]  # without the options and what reads as their value
    for value in MODES.get(name, ()):
        if all(word in argv if word.startswith("--") else placed[at:at + 1] == [word]
               for at, word in enumerate(value.split())):
            return value
    return DEFAULT_MODES.get(name)


def _cwd():
    try:
        return os.getcwd()
    except OSError:
        return None


def _exit_code(value):
    """The exit code sys.exit(value) gives, or None for a number outside a C int."""
    if value is None:
        return 0
    if isinstance(value, int):
        return value & 0xFF if -2 ** 31 <= value < 2 ** 31 else None
    return 1


def record(kind, name, *, mode=None, exit_code=None, elapsed_ms=None, session_id=None, cwd=None, caller=None,
           reasons=None, root=None):
    """Write one line (the module docstring) when the record is on. Never raises and never prints."""
    try:
        place = os.environ.get("DEVENV_USAGE_LOG")
        if place is not None and not Path(place).is_absolute():  # `off`, or a value that names no folder
            return
        state = _sibling("devenv_state")
        if state.dev_status(root=root)["state"] != "on":
            return
        run_log = _sibling("run_log")  # read only for a line that is written
        now = datetime.now(timezone.utc)
        if root is not None:  # the whole record moves under it
            folder = Path(root) / "usage"
        else:
            folder = state.default_root() / "usage" if place is None else Path(place)
        path = folder / f"{now:%Y-%m}.jsonl"
        if folder.is_symlink() or path.is_symlink():
            return
        known = isinstance(session_id, str) and run_log.SESSION_ID.fullmatch(session_id)
        line = json.dumps({
            "ts": f"{now:%Y-%m-%dT%H:%M:%SZ}", "version": run_log.VERSION, "kind": kind, "name": name, "mode": mode,
            "exit": run_log.integer_or_none(exit_code), "elapsed_ms": run_log.integer_or_none(elapsed_ms),
            "session_id": session_id if known else None, "cwd": cwd, "caller": caller if caller in MODES else None,
            "reasons": reasons,
        })  # ASCII: a folder name that is not UTF-8 still gives a line
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # one write call, its line break in front: neither a run at the same time nor a cut record breaks this one
        state.regular_write(path, ("\n" + line).encode("ascii"), append=True, mode=0o600)
    except Exception:  # the record is never a reason for a script to fail
        pass


def verdict(name, data, out, root=None):
    """One line for the call the hook `name` judged, from its input `data` and its answer `out` (None: no output)."""
    data, out = data if isinstance(data, dict) else {}, out or {}
    spec = out.get("hookSpecificOutput") or {}
    blocked = out.get("decision") == "block" or spec.get("permissionDecision") == "deny"
    if not blocked and data.get("devenv_judged") is not True:
        return
    codes = getattr(out.get("reason", spec.get("permissionDecisionReason")), "codes", ()) or (UNCODED,)
    reasons = [c if c in REASONS[name] else UNCODED for c in codes] if blocked else []
    if data.get("devenv_retry") is True and "retry" in REASONS[name]:  # the call came again after a block
        reasons.append("retry")
    reasons = list(dict.fromkeys(reasons)) or None
    cwd = data.get("cwd")
    record("hook", name, mode="block" if blocked else "pass", session_id=data.get("session_id"),
           cwd=cwd if isinstance(cwd, str) else None, root=root, reasons=reasons)


def command(name, run):
    """What run() returns or raises, unchanged, after one line for this run of the script `name`."""
    argv, cwd, started, code = sys.argv[1:], _cwd(), time.monotonic(), None
    try:
        value = run()
        code = _exit_code(value)
        return value
    except SystemExit as exc:
        code = _exit_code(exc.code)
        raise
    except KeyboardInterrupt:  # the process ends by the signal, not with a code
        raise
    except BaseException:
        code = 1
        raise
    finally:
        record("command", name, mode=_mode(name, argv), exit_code=code,
               elapsed_ms=round((time.monotonic() - started) * 1000),
               session_id=os.environ.get("CLAUDE_CODE_SESSION_ID"), cwd=cwd,
               caller=os.environ.get("DEVENV_USAGE_CALLER"))
