"""Usage record: one JSON line per run of an engine script and per call of a skill of this plugin. This docstring is the
one definition of the format.

Place: <home>/.claude/state/usage/<YYYY-MM>.jsonl (the UTC month the line is written in; no rotation by size). Keys, in
this order and no others:

  ts          when the line was written, `YYYY-MM-DDTHH:MM:SSZ` (UTC)
  version     run_log.VERSION
  kind        `command`: a script was run. `skill`: a skill was called (hook_usage.py)
  name        the script's file name; of a skill, the name of its folder under skills/
  mode        of a command, the subcommand, or the option that decides what the run does, as MODES below spells it. The
              value always comes from the tables, never from the arguments. A subcommand counts only in its place among
              the words that are neither an option nor right after an option written without `=` (which reads as its
              value); an option counts anywhere. null when nothing fits (an unknown word, an abbreviated option, a
              script without subcommands, and a subcommand right after an option that takes no value:
              `--verbose dev on`). handoff_state.py without one of its options is `handoff` (DEFAULT_MODES), its help
              and a wrong use too: their `exit` is 2.
              Of a skill, `typed` (the user typed it) or `model` (the model called it). A link command the user types
              (`/lean`) is `model`: its text makes the model call the skill
  exit        the exit code as a shell shows it (0 to 255); null when it is not known (an interrupt) and for a skill
  elapsed_ms  milliseconds from the call of the script's main to its end (the interpreter's start is not in it); null
              for a skill
  session_id  CLAUDE_CODE_SESSION_ID when it is a UUID, else null; of a skill, the hook input's session_id, likewise
  cwd         the folder the run started in; null when it cannot be read. Of a skill, the hook input's `cwd`; null when
              that is not a text
  caller      the engine script that started this run, when it says so (DEVENV_USAGE_CALLER) and MODES has that name;
              null for a skill

Arguments, output and error texts are never recorded, and of the environment only two values are: the session id when
it is a UUID, and `caller` when it is a name in MODES. Of the input of the skill hook only the session id (a UUID) and
`cwd` are: the skill's name comes from the plugin's own folder list.

A line is written only while developer mode is on (devenv_state.dev_status, read when the line is written).
DEVENV_USAGE_LOG moves or stops the record: `off` writes nothing, an absolute path is the folder to write in (still
only in developer mode), any other value, an empty one too, writes nothing. When the usage folder or the month's file is
a link nothing is written; links above that folder are not looked at. A folder made here is 0700 and a file 0600 (what
exists keeps its mode). A line that cannot be written is dropped without a word: a record never changes what a script
prints or its exit code. record(root=DIR) (the hook's --root: tests and replay) reads developer mode in DIR and writes
under DIR/usage; an absolute DEVENV_USAGE_LOG is not read then, `off` and the other values still stop the record.

A record starts with its line break and has none at its end, so a record cut short (a full disk) never spoils the next
one. A reader skips empty lines (the first line is one) and lines that do not parse. The file ends without a line
break: a shell's `while read` misses the last record.

Limits:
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
    "cross_verify_run.py": ("call", "start", "open"),
    "devenv_state.py": ("lean on", "lean off", "lean status", "dev on", "dev off", "dev status"),
    "dispatch_check.py": ("order --dry-run", "order", "close --abandon", "close --dry-run", "close",
                          "merge --dry-run", "merge", "plan --role", "plan --dry-run", "plan", "audit"),
    "doctor.py": ("dev on", "dev off", "dev status", "dev report", "init-project"),
    "handoff_state.py": ("--resume", "--append-history", "--carry"),
    "lane_ledger.py": ("add", "defer", "done", "drop", "baseline", "pending", "table", "check", "watch", "return"),
    "publish_check.py": (),
    "records.py": ("init", "add", "debt", "resolve", "check"),
    "records_move.py": ("check", "apply"),
    "review_exempt.py": ("record", "check"),
    "review_rounds.py": ("record", "status"),
    "rules_layer.py": ("paths", "priority", "second-judgment", "lanes-for", "points", "init-project"),
    "run_report.py": (),
    "test_runner.py": (),
}
DEFAULT_MODES = {"handoff_state.py": "handoff"}  # what the script does without any of its options in MODES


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
           root=None):
    """Write one line (the module docstring) when the record is on. Never raises and never prints."""
    try:
        place = os.environ.get("DEVENV_USAGE_LOG")
        if place is not None and not Path(place).is_absolute():  # `off`, or a value that names no folder
            return
        state, run_log = _sibling("devenv_state"), _sibling("run_log")
        if state.dev_status(root=root)["state"] != "on":
            return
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
        })  # ASCII: a folder name that is not UTF-8 still gives a line
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # one write call, its line break in front: neither a run at the same time nor a cut record breaks this one
        state.regular_write(path, ("\n" + line).encode("ascii"), append=True, mode=0o600)
    except Exception:  # the record is never a reason for a script to fail
        pass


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
