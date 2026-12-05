#!/usr/bin/env python3
"""SessionStart hook: records the start load of instruction files and tells a lean session about it.

  hook_session_start.py [--log PATH] [--root DIR] [--home DIR] [--bundle DIR]

Reads one SessionStart input (JSON object) on stdin; `cwd` (else the process folder) is the project and
`session_id` picks a session-scoped lean state.

1. Measures the files a session loads at start (context_budget.measure, next to this file) and appends the
   same line context_budget.py --record writes:
   `context-budget <UTC> <cwd> total=<bytes> cap=49152 status=ok|over files=<n> missing=<n>`
   to PATH (default ~/.claude/logs/context-budget.log; no environment variable changes it).
2. Lean mode on (devenv_state.lean_status, strict): prints one SessionStart `additionalContext` line, the
   `lean-mode: on (since …)` notice with the instruction to follow the lean skill's operating rules, plus
   the total and the three largest files when the total is over the cap. With no entry for this project (lean mode
   on by default) the notice is `lean-mode: on (default)` with the lean limits (rules_layer.limits) and the way to
   turn it off (`/devenv:lean-off`), and that notice is also the `systemMessage`, so the user sees it at every start
   while there is no entry. Lean off (the user's `on: false`) prints the `lean-mode: off (by the user, since …)`
   notice, also as the `systemMessage`, at every start while it is off (the state file guard cannot refuse every
   shell form, so an off is shown as well as guarded); an unreadable lean state prints a `lean-mode: unknown` notice. The line is capped at CONTEXT_CHARS, far
   under the harness's 10,000-character field limit.
3. events.record("session_start", lean_on, start_bytes=<total>) (developer mode only). A record that
   failed is shown to the user as a `systemMessage`.
4. Baseline (baseline_sync.auto_apply): an empty bundle prints nothing. Without the user's consent (given by
   /devenv:setup) one line points at /devenv:setup, unless the user declined this same version. With consent
   and a plugin version other than the one last applied, the conflict-free writes are applied after a backup
   and one line names what changed; when any conflict is open nothing is written and one line points at
   /devenv:setup. The line joins the additionalContext with ` · ` and is also the `systemMessage`, so the user
   sees it. A refusal (an unusable CLAUDE.md, a symbolic link, a held lock) is one `not applied` line; any
   other error in this step is a `systemMessage` only, and the session start goes on either way.

The cap is CAP (48 KiB, the design's start budget); no rules layer section sets it. start_verdict() is the
pure check the doctor shares: total over the cap is FAIL.

5. Priority: when the project layer or the user layer holds `## priority` (rules_layer.resolve_priority; the
   project layer's section wins whole), one block follows on its own lines: PRIORITY_HEAD, the classes
   highest first, PRIORITY_TAIL. No section, no block. A failure here is one stderr line; the start goes on.

6. Project-off: when the user layer's `## project-off` lists this repository (rules_layer.project_off_here), one
   `[devenv] project-off: <devices> off for this repository ...` line joins the additionalContext and the
   `systemMessage`, so a device turned off there never goes unnoticed. Skipped with --root and no --home.

7. Evidence seal (evidence_seal.start), after the baseline step so its writes are part of the seal: when this
   session never had a seal (no seal and no marker of it), the fingerprint of the evidence files goes to <state
   folder>/evidence-seal/<session id>.json, also when the session's project folder does not exist yet (the first
   session of a new project). A compact or resume start never writes one, and no start replaces an existing seal
   or one that was removed, so the Stop hook still finds a change made since its last compare. Nothing is printed
   when it is written or skipped. A seal that cannot be written is one stderr line and a `systemMessage`, and
   leaves the `<session id>.unsealed` marker for the first stop.

8. Latest handoff: on a `startup` or `clear` start (no `source` counts as startup), when this project has a
   handoff file (handoff_state.resolve_handoff, the file /devenv:resume-handoff picks with no argument, from the
   handoff folder of HOME), one `[devenv] latest handoff of this project: <path> (not read in this session)` line
   joins the additionalContext after the project-off line; it is not a `systemMessage`. Nothing is printed for
   `compact` or `resume`, with no handoff file, or with --root and no --home. A failure is one stderr line.

`--root DIR` (tests and replay only) replaces the state folder for devenv_state, events.record and the seal. With
`--root` and no `--home`, the baseline step is skipped, so a replay never writes into the real home folder.
`--home DIR` and `--bundle DIR` (tests only) replace the home folder and the bundle of the baseline step.
Exit codes: 0 done (with or without output). A usage error, input that is not a JSON object, a log line
that cannot be written, or an internal error prints `hook_session_start: <reason>` on stderr and exits 1:
the session still starts (SessionStart cannot be blocked) and the harness shows the hook error. Exit 2 is
never used.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import sys
import traceback
from pathlib import Path

CAP = 49152  # 48 * 1024, the same default as context_budget.DEFAULT_CAP
LARGEST = 3
PATH_CHARS = 160
CONTEXT_CHARS = 2000
LEAN_RULE = "follow the lean skill's operating rules (devenv:lean) for this session"
BASELINE_CHARS = 600
PLUGIN_ROOT = Path(__file__).resolve().parent.parent


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgumentError(message)


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def start_verdict(rows, cap=CAP) -> dict:
    """Pure: rows are (path, size or None) as context_budget.measure returns them.
    {"status": "PASS"|"FAIL", "total", "cap", "largest": [(path, size)] (at most 3, largest first)}."""
    sized = [(p, s) for p, s in rows if s is not None]
    total = sum(s for _, s in sized)
    largest = sorted(sized, key=lambda row: (-row[1], str(row[0])))[:LARGEST]
    return {"status": "FAIL" if total > cap else "PASS", "total": total, "cap": cap, "largest": largest}


def one_line(text: str) -> str:
    """Control characters (a newline in a file name, for one) become `?`, so the notice stays one line."""
    return "".join("?" if ord(ch) < 32 or ord(ch) == 127 else ch for ch in text)


def shown_path(path: Path, home: Path) -> str:
    text = str(path)
    if text.startswith(str(home) + os.sep):
        text = "~" + text[len(str(home)):]
    text = one_line(text)
    return text if len(text) <= PATH_CHARS else "…" + text[-(PATH_CHARS - 1):]


def default_line(limits: dict | None) -> str:
    """The `lean-mode: on (default)` notice with the limits (rules_layer limits; left out when None, they could not
    be read) and the way to turn lean mode off."""
    values = "" if limits is None else (
        f"limits: Read {limits['read_bytes']} bytes/{limits['read_lines']} lines, Bash output "
        f"{limits['bash_bytes']} bytes/{limits['bash_lines']} lines, returns {limits['return_lines']} "
        f"lines/{limits['return_chars']} characters; ")
    return f"lean-mode: on (default); {values}the user turns it off for this project by typing /devenv:lean-off"


def lean_off_line(lean: dict) -> str:
    """The `lean-mode: off (by the user, since …)` notice (devenv_state.lean_label). The state file guard cannot
    refuse every shell form, so an off is shown, to the model and the user, at every start while it lasts."""
    return f"lean-mode: {load_sibling('devenv_state').lean_label(lean)}"


def notice(lean: dict, verdict: dict, home: Path, limits: dict | None = None) -> str | None:
    """The additionalContext line. On by default (scope `default`) the line opens with default_line(limits); off (the
    user's `on: false`) it is lean_off_line(lean) alone."""
    if lean.get("on") is None:
        return ("lean-mode: unknown (state file unreadable); the hooks judge it as on; run /devenv:lean status to "
                "check it")
    if not lean.get("on"):
        return lean_off_line(lean)
    if lean.get("scope") == "default":
        parts = [f"{default_line(limits)}; {LEAN_RULE}"]
    else:
        since = f" (since {lean['since']})" if lean.get("since") else ""
        parts = [f"lean-mode: on{since}; {LEAN_RULE}"]
    if verdict["status"] == "FAIL":
        big = ", ".join(f"{shown_path(p, home)} {s}" for p, s in verdict["largest"])
        parts.append(f"context-budget over: total={verdict['total']} cap={verdict['cap']}; largest: {big}")
    line = one_line(" · ".join(parts))
    return line if len(line) <= CONTEXT_CHARS else line[:CONTEXT_CHARS - 1] + "…"


def lean_limits(cwd) -> dict | None:
    """The lean limits for `cwd` (the user layer of HOME, then the project layer: the return gate's and the Bash hook's
    reading); None, with one stderr line, when they cannot be read (the notice then carries no values)."""
    try:
        rules = load_sibling("rules_layer")
        values, _ = rules.limits(load_sibling("hook_bash").rule_paths(rules, str(cwd)))
        return values
    except Exception as exc:  # a broken rules file or engine file never stops the session start
        print(f"hook_session_start: lean limits not read ({type(exc).__name__}: {exc})", file=sys.stderr)
        return None


def baseline_step(args, home: Path) -> tuple:
    """(additionalContext line or None, systemMessage or None) of the baseline step."""
    if args.root is not None and args.home is None:
        return None, None  # tests and replay: never the real home folder
    bundle = Path(args.bundle) if args.bundle else PLUGIN_ROOT / "baseline"
    try:
        sync = load_sibling("baseline_sync")
    except Exception as exc:  # a broken engine file must not stop the session start
        return None, f"devenv: baseline step failed ({type(exc).__name__}: {one_line(str(exc))[:200]})"
    try:
        line = sync.auto_apply(Path(args.home) if args.home else home, bundle)
    except sync.SyncError as exc:
        line = f"devenv baseline: not applied ({exc}); the user can review it with /devenv:setup"
    except Exception as exc:
        return None, f"devenv: baseline step failed ({type(exc).__name__}: {one_line(str(exc))[:200]})"
    if line is None:
        return None, None
    line = one_line(line)
    return (line if len(line) <= BASELINE_CHARS else line[:BASELINE_CHARS - 1] + "…"), None


PRIORITY_HEAD = "[devenv priority] Work order classes for this project, highest first:"
PRIORITY_TAIL = "Within a class, follow the default order rule."


def priority_block(args, cwd, home: Path):
    """The `## priority` block for additionalContext, or None. Skipped with --root and no --home (replay)."""
    if args.root is not None and args.home is None:
        return None
    try:
        rules = load_sibling("rules_layer")
        _, classes, _ = rules.resolve_priority(Path(cwd), Path(args.home) if args.home else home)
    except Exception as exc:  # a broken rules file or engine file never stops the session start
        print(f"hook_session_start: priority not read ({type(exc).__name__}: {exc})", file=sys.stderr)
        return None
    if not classes:
        return None
    lines = [PRIORITY_HEAD] + [f"{i}. {one_line(cid)}: {one_line(text)}" for i, (cid, text) in enumerate(classes, 1)]
    return "\n".join(lines + [PRIORITY_TAIL])


def project_off_line(args, cwd, home: Path):
    """The `[devenv] project-off: ...` line when the user layer's `## project-off` lists this repository, else None.
    Skipped with --root and no --home (replay). A failure here is one stderr line."""
    if args.root is not None and args.home is None:
        return None
    try:
        rules = load_sibling("rules_layer")
        user = rules.user_file(Path(args.home) if args.home else home)[0]
        devices, _, _ = rules.project_off_here(user, str(cwd))
    except Exception as exc:  # a broken rules file or engine file never stops the session start
        print(f"hook_session_start: project-off not read ({type(exc).__name__}: {exc})", file=sys.stderr)
        return None
    if not devices:
        return None
    names = ", ".join(d for d in rules.PROJECT_OFF_DEVICES if d in devices)
    return (f"[devenv] project-off: {names} off for this repository (`## project-off` in "
            f"~/.claude/devenv.local.md)")


def handoff_line(args, data, given, home: Path):
    """The `[devenv] latest handoff of this project: <path> (not read in this session)` line, or None. Only a
    startup or clear start (no `source` counts as startup) names it: a compact or resume session may have read the
    handoff already. Skipped with --root and no --home (replay). The file is the one /devenv:resume-handoff picks
    with no argument (handoff_state.resolve_handoff) from the handoff folder of HOME; --home does not move it.
    A failure here is one stderr line."""
    if args.root is not None and args.home is None:
        return None
    source = data.get("source", "startup")
    if source not in ("startup", "clear"):
        return None
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # a load WARNING prints to stdout, which is the hook's JSON
            project = load_sibling("devenv_state").git_project(given)["project"]
            chosen = load_sibling("handoff_state").resolve_handoff(None, project)[0]  # its warnings are dropped
    except (Exception, SystemExit) as exc:  # a broken engine file never stops the session start
        print(f"hook_session_start: latest handoff not read ({type(exc).__name__}: {exc})", file=sys.stderr)
        return None
    if chosen is None:
        return None
    return f"[devenv] latest handoff of this project: {shown_path(chosen, home)} (not read in this session)"


def evidence_seal_step(args, data, home: Path):
    """Writes this session's evidence seal when it has none (evidence_seal.start); None when written or skipped,
    else the reason, also printed as one stderr line. The seal goes under the state folder (--root, else
    <home>/.claude/state)."""
    base = Path(args.home) if args.home else Path(home)
    state = Path(args.root) if args.root is not None else base / ".claude" / "state"
    try:
        error = load_sibling("evidence_seal").start(data, state, base)
    except Exception as exc:  # a broken engine file must not stop the session start
        error = f"{type(exc).__name__}: {exc}"
    if error is not None:
        print(f"hook_session_start: evidence seal not written ({error})", file=sys.stderr)
    return error


def run(args, data) -> int:
    budget = load_sibling("context_budget")
    raw_cwd = data.get("cwd")
    given = raw_cwd if isinstance(raw_cwd, str) and raw_cwd else os.getcwd()
    # The budget measures the resolved folder; lean mode is judged on the cwd as given, like the other hooks,
    # so devenv_state.git_project alone decides the project key.
    cwd = Path(given).resolve()
    rows = budget.measure(cwd)
    line, total = budget.build_line(cwd, CAP, rows)
    log = Path(args.log) if args.log else budget.home_dir() / ".claude" / "logs" / "context-budget.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
    except OSError as exc:
        print(f"hook_session_start: context-budget line not written to {log} ({type(exc).__name__}: {exc})",
              file=sys.stderr)
        return 1
    session_id = data.get("session_id") if isinstance(data.get("session_id"), str) else None
    lean = load_sibling("devenv_state").lean_status(given, session_id, root=args.root, strict=True)
    failed = load_sibling("events").record("session_start", lean_on=lean.get("on"), root=args.root,
                                           start_bytes=total)
    out, parts = {}, []
    default = lean.get("scope") == "default"
    limits = lean_limits(given) if default else None
    text = notice(lean, start_verdict(rows), budget.home_dir(), limits)
    if text is not None:
        parts.append(text)
    baseline, baseline_error = baseline_step(args, budget.home_dir())
    if baseline is not None:
        parts.append(baseline)
    off_line = project_off_line(args, given, budget.home_dir())
    if off_line is not None:
        parts.append(off_line)
    handoff = handoff_line(args, data, given, budget.home_dir())
    if handoff is not None:
        parts.append(handoff)  # additionalContext only: the user's screen does not need it at every start
    block = priority_block(args, cwd, budget.home_dir())
    seal_error = evidence_seal_step(args, data, budget.home_dir())  # after the baseline step: its writes are sealed
    context = "\n".join(p for p in (" · ".join(parts), block) if p)
    if context:
        out["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": context}
    messages = [f"devenv: session_start event not recorded ({one_line(failed)[:200]})"] if failed else []
    if default:
        messages.append(default_line(limits))  # the user sees, at every start, that lean mode is on by default
    if lean.get("on") is False:
        messages.append(lean_off_line(lean))  # and, at every start while it lasts, that it is off
    if baseline is not None:
        messages.append(baseline)  # the user sees what the baseline step did to their files
    if baseline_error:
        messages.append(baseline_error)
    if off_line is not None:
        messages.append(off_line)  # the user sees which devices are off here
    if seal_error is not None:
        messages.append(f"devenv: evidence seal not written ({one_line(seal_error)[:200]}); the first stop says it "
                        f"could not compare")
    if messages:
        out["systemMessage"] = " · ".join(messages)
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    try:
        parser = Parser(prog="hook_session_start.py", description="devenv SessionStart hook")
        parser.add_argument("--log", default=None, help="context-budget log file (default under ~/.claude/logs)")
        parser.add_argument("--root", default=None, help="state folder for tests and replay only")
        parser.add_argument("--home", default=None, help="home folder of the baseline step (tests only)")
        parser.add_argument("--bundle", default=None, help="baseline bundle folder (tests only)")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        print(f"hook_session_start: {exc}", file=sys.stderr)
        return 1
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        print(f"hook_session_start: stdin is not JSON ({exc})", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("hook_session_start: stdin is not a JSON object", file=sys.stderr)
        return 1
    try:
        return run(args, data)
    except Exception as exc:  # report every engine error; never exit 0 over it, never 2
        tail = traceback.format_exc().strip().splitlines()[-3:]
        print(f"hook_session_start: internal error ({type(exc).__name__}: {exc})", file=sys.stderr)
        print("\n".join(tail), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
