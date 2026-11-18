#!/usr/bin/env python3
"""The two reviewers of /devenv:cross-verify: the model and effort of the Claude lane and of the codex lane.

Each of the four fields (claude model, claude effort, codex model, codex effort) is resolved on its own, the first
layer that gives it wins: the call's flags, then the user layer, then the engine defaults (ENGINE_DEFAULTS,
the one place in this file that names a model). The user layer is `## cross-verify` in ~/.claude/devenv.local.md;
the older file name and the project's .claude/devenv.local.md are never read (a project section is reported by the
rules layer as outside the override points). Every key is optional; a missing key leaves its field to the engine
default.

  ## cross-verify
  claude-models: <name>, <name>   the candidates, one to five distinct names; the first is the lane's default
  claude-effort: <effort>         low, medium, high, xhigh or max
  codex-models: <name>, <name>    the same, for the codex lane
  codex-effort: <effort>          one lowercase word

A model named by the call must be one of its lane's candidates, compared as written; without the `*-models` key the
one candidate is the engine default. The grammar of a name and of an effort is the one of cross_critic.py.

CLI (`--home DIR` replaces the home folder, for tests; no help flag, so every stdout is the three lines or empty).
The script writes no file of its own; a run may leave bytecode caches of the scripts it loads in scripts/__pycache__.
  cross_verify.py resolve [--claude-model M] [--claude-effort E] [--codex-model M] [--codex-effort E]
    exit 0, three lines on stdout:
      claude model=<M> effort=<E> model-from=<call|user|engine> effort-from=<call|user|engine>
      codex model=<M> effort=<E> model-from=<call|user|engine> effort-from=<call|user|engine>
      candidates claude=<M1,M2> codex=<M1>
    warnings (unknown or repeated keys) go to stderr.
Exit: 0 resolved · 1 the user file is unreadable, not UTF-8 or a symbolic link (`error: ...`) · 2 a call value is
refused (`refused: ...`) or the command line is wrong · 3 the user section is invalid (`invalid: <key>: ...`).
The checks run in that order: the user file, the user section, then the call. On any exit but 0 stdout is empty.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import stat
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


def load_cross_critic():
    """cross_critic.py by its path (an isolated run does not put this folder on sys.path)."""
    spec = importlib.util.spec_from_file_location("devenv_cross_verify_cross_critic", SCRIPTS / "cross_critic.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CRITIC = load_cross_critic()
SECTION = "cross-verify"
TOOL = CRITIC.TOOL
LANES = ("claude", TOOL)
ENGINE_DEFAULTS = {"claude": {"model": "fable", "effort": "high"}, TOOL: {"model": "gpt-6.2-astra", "effort": "high"}}
KEYS = tuple(f"{lane}-{field}" for lane in LANES for field in ("models", "effort"))
MAX_CANDIDATES = 5
EXIT_OK, EXIT_FAIL, EXIT_REFUSED, EXIT_INVALID = 0, 1, 2, 3


class Failure(Exception):
    """A run that prints nothing on stdout: the exit code and the stderr lines."""

    def __init__(self, code: int, lines: list[str]):
        super().__init__(lines[0])
        self.code, self.lines = code, lines


def effort_error(lane: str, value: str) -> str | None:
    """Why `value` is not an effort of `lane`, or None."""
    if lane == "claude":
        return None if value in CRITIC.CLAUDE_EFFORTS else f"not one of {', '.join(CRITIC.CLAUDE_EFFORTS)}"
    return None if CRITIC.TOOL_EFFORT_RE.fullmatch(value) else "not one lowercase word"


def candidates_of(raw: str) -> tuple[list[str], str | None]:
    """(candidates, None) or ([], why) for a `*-models` value."""
    names = [item.strip() for item in raw.split(",")]
    for name in names:
        if not name:
            return [], "an empty item"
        if not CRITIC.MODEL_RE.fullmatch(name):
            return [], f"{name!r} is not one model name"
    if len(names) > MAX_CANDIDATES:
        return [], f"{len(names)} candidates (at most {MAX_CANDIDATES})"
    if len(set(names)) != len(names):
        return [], "a candidate is given twice"
    return names, None


def user_values(home: Path | None) -> tuple[dict, list[str]]:
    """({key: raw value}, warnings) from the user layer section. Raises Failure (exit 1)."""
    path = CRITIC.user_path(home)
    try:  # one lstat: Path.exists and is_symlink read some OSErrors as False, and which ones depends on the version
        mode = os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return {}, []
    except OSError:
        raise Failure(EXIT_FAIL, [f"error: user rules file unreadable: {path}"]) from None
    if stat.S_ISLNK(mode):
        raise Failure(EXIT_FAIL, [f"error: user rules file is a symbolic link: {path}"])
    try:
        found = CRITIC.load_rules_layer().section_lines(path, SECTION)
    except (OSError, UnicodeDecodeError):
        raise Failure(EXIT_FAIL, [f"error: user rules file unreadable: {path}"]) from None
    values, warns = {}, []
    for key, raw, _ in found:
        if key not in KEYS:
            warns.append(f"WARNING: {SECTION} unknown key in {path}: {key}")
            continue
        if key in values:
            warns.append(f"WARNING: {SECTION} {key} given twice in {path}; the last one is used")
        values[key] = raw
    return values, warns


def resolve(home: Path | None, call: dict) -> tuple[list[str], list[str]]:
    """(stdout lines, warnings) for the call's values {(lane, "model" | "effort"): value or None}.
    Raises Failure; its lines come before the warnings."""
    values, warns = user_values(home)
    candidates, invalid = {}, []
    for lane in LANES:
        key = f"{lane}-models"
        if key in values:
            candidates[lane], why = candidates_of(values[key])
            if why:
                invalid.append(f"invalid: {key}: {why}")
        else:
            candidates[lane] = [ENGINE_DEFAULTS[lane]["model"]]
        key = f"{lane}-effort"
        why = effort_error(lane, values[key]) if key in values else None
        if why:
            invalid.append(f"invalid: {key}: {values[key]!r} is {why}")
    if invalid:
        raise Failure(EXIT_INVALID, invalid + warns)
    out, refused = [], []
    for lane in LANES:
        model, model_from = candidates[lane][0], ("user" if f"{lane}-models" in values else "engine")
        given = call[(lane, "model")]
        if given is not None:
            if given in candidates[lane]:
                model, model_from = given, "call"
            else:
                refused.append(f"refused: {lane} model {given} is not a candidate ({','.join(candidates[lane])})")
        effort, effort_from = ENGINE_DEFAULTS[lane]["effort"], "engine"
        if f"{lane}-effort" in values:
            effort, effort_from = values[f"{lane}-effort"], "user"
        given = call[(lane, "effort")]
        if given is not None:
            why = effort_error(lane, given)
            if why:
                refused.append(f"refused: {lane} effort {given} is {why}")
            else:
                effort, effort_from = given, "call"
        out.append(f"{lane} model={model} effort={effort} model-from={model_from} effort-from={effort_from}")
    if refused:
        raise Failure(EXIT_REFUSED, refused + warns)
    out.append("candidates " + " ".join(f"{lane}={','.join(candidates[lane])}" for lane in LANES))
    return out, warns


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cross_verify.py", description="The two reviewers of cross-verify",
                                     allow_abbrev=False, add_help=False)
    sub = parser.add_subparsers(dest="command", required=True)
    resolver = sub.add_parser("resolve", allow_abbrev=False, add_help=False)
    resolver.add_argument("--home", help=argparse.SUPPRESS)
    for lane in LANES:
        resolver.add_argument(f"--{lane}-model")
        resolver.add_argument(f"--{lane}-effort")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    home = Path(args.home) if args.home else None
    call = {(lane, field): getattr(args, f"{lane}_{field}") for lane in LANES for field in ("model", "effort")}
    try:
        out, warns = resolve(home, call)
    except Failure as exc:
        sys.stderr.write("".join(ln + "\n" for ln in exc.lines))
        return exc.code
    sys.stderr.write("".join(ln + "\n" for ln in warns))
    sys.stdout.write("".join(ln + "\n" for ln in out))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
