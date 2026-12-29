#!/usr/bin/env python3
"""Starts a command apart from its caller and answers whether it has ended, so a command that outlasts a tool call's
time limit is not cut off and nobody has to wait on a background run.

  run_detached.py start --log FILE [--cwd DIR] [--name NAME] -- COMMAND...
  run_detached.py status MARKER-OR-LOG
  run_detached.py wait MARKER-OR-LOG [--timeout SECONDS]

start   returns as soon as the command runs and prints `run: <id>`, `log: <path>` and `marker: <path>`. A supervisor
        process in a session of its own starts COMMAND (an argument list, never a shell line) in another new session,
        with the caller's environment, no standard input, and standard output and standard error into FILE. Both go on
        when the tool call or the session that called start ends. FILE and its marker must not exist yet. While the
        run of FILE still goes, a start of the same command in the same folder starts nothing: it prints
        `already running`, the run id, the log, the marker, when the run started, `why:` when the answer has one, and
        the `wait` command, and exits 0.
        Another command or folder is refused with that `wait` command. For a run that ended, was cut or cannot be
        told, the refusal gives the `status` command.
--cwd   the folder the command runs in (default: the caller's).
--name  a label kept in the marker and shown with each answer.
status  answers once, without waiting.
wait    returns when the run is no longer running, or after --timeout seconds (default 540, under the 600-second
        limit of a tool call) with `running`.

The marker is `<FILE>.run.json`, written by replacing the file: the argument list, the folder, the process number and
start time of the supervisor and of the command, when the run started and ended, and the exit code (128 + N for a
command ended by signal N). No environment value is written.

An answer starts with `state:`, ends with the last lines of the log, and the exit code of status and wait names it:

  0  finished  the marker has the end; `exit:` is the command's exit code
  3  running   the supervisor or the command runs, with the start time the marker holds
  4  cut       no end in the marker, and neither process runs (gone, or its number now belongs to another process)
  5  unknown   no marker, a marker that cannot be read, processes that cannot be looked at, or a supervisor that is
               gone and left the command's process unrecorded; `why:` says which

Exit 2: a usage error, or a start that is refused (a refused start leaves no new log and no marker), among them any
system that is neither macOS nor Linux.

Limits: the answers are about the machine that started the run. Only the supervisor and the command are looked at, not
what the command starts. A supervisor that dies while its command runs leaves no exit code. On macOS the start times
come from /bin/ps: where it cannot run, start is refused and a run without an end is unknown. The marker holds the
argument list as given, so a secret passed as an argument is in it. No command stops a run, and the number of runs is
not limited.
"""
import argparse
import importlib.util
import json
import math
import os
import shlex
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

MARKER_SUFFIX = ".run.json"
SUPERVISE_FLAG = "--supervise"
REFUSED = 2
CODES = {"finished": 0, "running": 3, "cut": 4, "unknown": 5}
KEYS = {"id", "name", "command", "cwd", "log", "supervisor", "child", "start", "end", "exit"}
DEFAULT_TIMEOUT = 540.0
POLL = 1.0
TAIL_LINES = 10
TAIL_BYTES = 64 * 1024
LINE_CHARS = 400
PS_SECONDS = 30


class Refused(Exception):
    pass


def process_info(pid):
    """(start time as a text, ended) of the process `pid`, or None when there is none; OSError when that cannot be
    told. `ended`: it has exited and waits to be reaped."""
    if sys.platform.startswith("linux"):
        try:
            text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        except (FileNotFoundError, ProcessLookupError):
            if not Path("/proc/self/stat").exists():
                raise OSError("/proc is not there")
            return None
        fields = text.rsplit(")", 1)[1].split()  # what follows the command name: state first, start time 20th
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
        return f"{boot} {fields[19]}", fields[0] in ("Z", "X", "x")
    try:  # the fixed locale and zone make the text the same whoever asks
        done = subprocess.run(["/bin/ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env={"LC_ALL": "C", "TZ": "UTC0"},
                              timeout=PS_SECONDS)
    except subprocess.TimeoutExpired:
        raise OSError("ps did not answer")
    words = done.stdout.split()
    if done.returncode == 1 and not words and not done.stderr.strip():
        return None
    if done.returncode != 0 or len(words) < 2:
        raise OSError(done.stderr.strip() or f"ps ended with {done.returncode}")
    return " ".join(words[1:]), words[0].startswith("Z")


def identity(pid):
    info = process_info(pid)
    return None if info is None else {"pid": pid, "started": info[0]}


def runs(who):
    """Whether the process a marker recorded still runs: the same number with the same start time."""
    info = process_info(who["pid"])
    return info is not None and info[0] == who["started"] and not info[1]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def marker_of(text):
    """The marker of a run named by its marker or by its log."""
    path = Path(text).absolute()
    return path if path.name.endswith(MARKER_SUFFIX) else path.parent / (path.name + MARKER_SUFFIX)


def write_marker(marker, record):
    temp = marker.with_name(f"{marker.name}.{os.getpid()}.tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(record, handle, indent=1)
    os.replace(temp, marker)


def is_process(who):
    return (isinstance(who, dict) and type(who.get("pid")) is int and who["pid"] > 0
            and isinstance(who.get("started"), str))


def well_formed(record):
    if not isinstance(record, dict) or not KEYS <= record.keys():
        return False
    if not all(isinstance(record[key], str) for key in ("id", "cwd", "log", "start")):
        return False
    if not (record["name"] is None or isinstance(record["name"], str)):
        return False
    if not (isinstance(record["command"], list) and all(isinstance(word, str) for word in record["command"])):
        return False
    if not (is_process(record["supervisor"]) and (record["child"] is None or is_process(record["child"]))):
        return False
    if record["end"] is None:
        return record["exit"] is None
    return isinstance(record["end"], str) and type(record["exit"]) is int


def read_marker(marker):
    """(record, None), or (None, why) when there is no record to go by."""
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"no marker at {marker}"
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8, not JSON
        return None, f"the marker {marker} cannot be read ({type(exc).__name__})"
    if not well_formed(record):
        return None, f"{marker} is not a run marker"
    return record, None


def judge(marker):
    """(state, record or None, why or None) of the run of `marker`."""
    record, why = read_marker(marker)
    if record is None:
        return "unknown", None, why
    if record["end"] is not None:
        return "finished", record, None
    try:
        if runs(record["supervisor"]):
            return "running", record, None
        # The supervisor may have written the end and left between the read and the look at it.
        record, why = read_marker(marker)
        if record is None:
            return "unknown", None, why
        if record["end"] is not None:
            return "finished", record, None
        if record["child"] is None:
            return "unknown", record, "the command's process was not recorded, so it cannot be told whether it runs"
        if runs(record["child"]):
            return "running", record, "the supervisor is gone, so no exit code will be written"
    except OSError as exc:
        return "unknown", record, f"the processes cannot be looked at ({exc})"
    return "cut", record, "no end in the marker, and neither the supervisor nor the command runs"


def log_tail(log):
    try:
        with log.open("rb") as handle:
            handle.seek(max(0, handle.seek(0, 2) - TAIL_BYTES))
            data = handle.read(TAIL_BYTES)
    except OSError as exc:
        return [f"(the log cannot be read: {type(exc).__name__})"]
    return [line[:LINE_CHARS] for line in data.decode("utf-8", errors="replace").splitlines()[-TAIL_LINES:]]


def report(state, record, why):
    print(f"state: {state}")
    if why:
        print(f"why: {why}")
    if record is not None:
        if state == "finished":
            print(f"exit: {record['exit']}")
        print(f"run: {record['id']}")
        if record["name"] is not None:
            print(f"name: {record['name']}")
        print(f"log: {record['log']}")
        lines = log_tail(Path(record["log"]))
        if lines:
            print("end of the log:")
            print("\n".join(lines))
    return CODES[state]


def wait(marker, timeout):
    deadline = time.monotonic() + timeout
    while True:
        found = judge(marker)
        left = deadline - time.monotonic()
        if found[0] != "running" or left <= 0:
            return report(*found)
        time.sleep(min(POLL, left))


def utf8_output():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def supervise():
    """The process `start` leaves behind: it starts the command, waits for it and writes the marker. Its standard input
    holds the run, and one line on its standard output tells `start` how the command started."""
    utf8_output()
    spec = json.load(sys.stdin)
    log, marker = Path(spec["log"]), marker_of(spec["log"])
    try:
        record = {**spec, "supervisor": identity(os.getpid()), "child": None, "start": now(), "end": None,
                  "exit": None}
        write_marker(marker, record)
        with log.open("ab") as out:
            child = subprocess.Popen([*spec["command"]], cwd=spec["cwd"], stdin=subprocess.DEVNULL, stdout=out,
                                     stderr=subprocess.STDOUT, start_new_session=True)
    except (OSError, ValueError) as exc:  # ValueError: a null byte in an argument
        marker.unlink(missing_ok=True)
        print("error " + " ".join(f"the command did not start: {exc}".split()), flush=True)
        return REFUSED
    try:
        record["child"] = identity(child.pid)
        write_marker(marker, record)
    except OSError as exc:  # the end is still to be written: go on
        print(f"run_detached: the command's process was not recorded ({exc})", file=sys.stderr, flush=True)
    try:
        print("ok", flush=True)
        with open(os.devnull, "wb") as null:
            os.dup2(null.fileno(), sys.stdout.fileno())
    except OSError:  # `start` is gone; the run is not its business
        pass
    code = child.wait()
    record.update(end=now(), exit=128 - code if code < 0 else code)
    write_marker(marker, record)
    return 0


def start(log_text, command, cwd_text, name):
    if not command:
        raise Refused("the command goes after `--`")
    cwd = Path(cwd_text or ".").absolute()
    if not cwd.is_dir():
        raise Refused(f"--cwd is not a folder: {cwd}")
    log = Path(log_text).absolute()  # not resolved: a link at the path counts as a file that exists
    if log.name.endswith(MARKER_SUFFIX):
        raise Refused(f"--log must not end in {MARKER_SUFFIX}, the name of a marker: {log}")
    try:
        if identity(os.getpid()) is None:
            raise OSError("this process is not listed")
    except OSError as exc:
        raise Refused(f"process start times cannot be read here ({exc})")
    marker = marker_of(log)
    if marker.exists() or marker.is_symlink():
        state, record, why = judge(marker)
        running = state == "running"
        follow = shlex.join([sys.executable, str(Path(__file__).resolve()), "wait" if running else "status",
                             str(marker)])
        if not running:
            raise Refused(f"the marker exists: {marker}; give a new --log; see that run: {follow}")
        if (record["command"], record["cwd"]) != (command, str(cwd)):
            raise Refused(f"a run with this log is still running: {marker}, of another command or folder; give a new "
                          f"--log, or wait for it: {follow}")
        print("already running: the same command in the same folder runs with this log; nothing was started")
        print(f"run: {record['id']}\nlog: {record['log']}\nmarker: {marker}\nstart: {record['start']}")
        if why:
            print(f"why: {why}")
        print("for a run after a change, give a new --log")
        print(f"wait: {follow}")
        return 0
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Refused(f"the folder of the log cannot be made: {exc}")
    try:
        log.open("xb").close()  # claims the path: of two starts with it, one gets past here
    except FileExistsError:
        raise Refused(f"the log exists: {log}; give a new --log")
    except OSError as exc:
        raise Refused(f"the log cannot be made: {exc}")
    spec = {"id": uuid.uuid4().hex, "name": name, "command": command, "cwd": str(cwd), "log": str(log)}
    try:
        with log.open("ab") as errors:  # a supervisor that fails says why in the log
            supervisor = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), SUPERVISE_FLAG],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                          start_new_session=True, text=True, encoding="utf-8")
    except OSError as exc:
        log.unlink(missing_ok=True)
        raise Refused(f"the supervisor did not start: {exc}")
    try:
        supervisor.stdin.write(json.dumps(spec))
        supervisor.stdin.close()
    except OSError:  # it ended already: there is no answer to read
        pass
    reply = supervisor.stdout.readline().strip()
    supervisor.stdout.close()
    if reply.startswith("error "):
        log.unlink(missing_ok=True)
        raise Refused(reply[len("error "):])
    if reply != "ok":
        raise Refused(f"the supervisor ended before it answered; see {log}, and ask `status` about it")
    print(f"run: {spec['id']}\nlog: {log}\nmarker: {marker}")
    return 0


def seconds(text):
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0 <= value < math.inf:
        raise argparse.ArgumentTypeError(f"not a number of seconds: {text!r}")
    return value


def build_parser():
    parser = argparse.ArgumentParser(prog="run_detached.py",
                                     description="Start a command apart from its caller and tell whether it ended.")
    sub = parser.add_subparsers(dest="action", required=True)
    begin = sub.add_parser("start", usage="run_detached.py start --log FILE [--cwd DIR] [--name NAME] -- COMMAND...")
    begin.add_argument("--log", required=True)
    begin.add_argument("--cwd")
    begin.add_argument("--name")
    sub.add_parser("status").add_argument("run", metavar="MARKER-OR-LOG")
    waiting = sub.add_parser("wait")
    waiting.add_argument("run", metavar="MARKER-OR-LOG")
    waiting.add_argument("--timeout", type=seconds, default=DEFAULT_TIMEOUT)
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    utf8_output()
    # The command of `start` is taken as it is, its own `--` and options too.
    cut = len(argv)
    if argv[:1] == ["start"]:
        try:
            cut = argv.index("--")
        except ValueError:  # no command: `start` says so
            pass
    args = build_parser().parse_args(argv[:cut])
    try:
        if not (sys.platform == "darwin" or sys.platform.startswith("linux")):
            raise Refused(f"only macOS and Linux are supported, not {sys.platform}")
        if args.action == "start":
            return start(args.log, argv[cut + 1:], args.cwd, args.name)
    except Refused as exc:
        print(f"run_detached: {exc}", file=sys.stderr)
        return REFUSED
    marker = marker_of(args.run)
    return report(*judge(marker)) if args.action == "status" else wait(marker, args.timeout)


if __name__ == "__main__":
    if sys.argv[1:] == [SUPERVISE_FLAG]:  # the supervisor of a run: no usage line of its own
        sys.exit(supervise())
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("run_detached.py", main) if usage_log else main())
