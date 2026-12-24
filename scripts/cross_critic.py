#!/usr/bin/env python3
"""The user's cross critic choice: which second reviewer runs next to the critic lane, with which model and effort.

The choice lives in the user layer only, `## cross-critic` in ~/.claude/devenv.local.md (the older file name is
never read or written): a project file is in the repository the model edits every day, and which outside tool
and model run is the user's call. Whether a project calls the cross critic at all is the project's own
`## external-critic` override point (engine default: off).

  ## cross-critic
  provider: codex | claude | none
  model: <name>             codex and claude: the model to run (one word)
  effort: <effort>          claude: low, medium, high, xhigh or max; codex: one lowercase word (its CLI checks it)
  fallback-model: <name>    codex only: the Claude model used when the quota check exits 2, or `none`
  fallback-effort: <effort> codex only, when fallback-model is not none: a Claude effort
  asked: <date>             written by `set`; informational

Nothing has a default. A missing section is `unset` and a bad one is `invalid`: the caller asks the user once,
saves the answer with `set`, and goes on. The engine never picks a model or an effort, with one exception the user
asks for by name: `model: astra` (codex) is a family name, stored as written, and `get` and `set` print the newest
release of it that the tool's model list shows (model_names of cross_verify.py; the engine default name and a
WARNING on stderr when the list gives none). The printed name is the one to hand to the tool. An exact name stays as
written, so a choice saved with one follows the newest release only after that line is changed to `astra`.

CLI (`--home DIR` replaces the home folder, for tests):
  cross_critic.py get       one line on stdout:
                              provider=codex model=M effort=E fallback-model=F fallback-effort=G
                              provider=codex model=M effort=E fallback-model=none
                              provider=claude model=M effort=E
                              provider=none
                              unset: ask the user                      (exit 3)
                              invalid: <reason>; ask the user          (exit 3)
                            warnings (unknown or repeated keys, a model list that gives no release) go to stderr.
  cross_critic.py set --provider P [--model M --effort E] [--fallback-model F [--fallback-effort G]]
                            validates, then writes the section (replacing every `## cross-critic` section, the
                            first in place) and prints the `get` line. Every other byte of the file is kept.
  cross_critic.py detect    `codex=found` or `codex=missing`: a PATH lookup only, the tool is never run.
  cross_critic.py recommend one line on stdout, read-only: the engine defaults of /devenv:cross-verify, which setup
                            shows as the recommended values of its question 4:
                              recommend: codex model=M effort=E \u00b7 claude model=A effort=F
                            (the values are read from ENGINE_DEFAULTS in cross_verify.py, never written twice; the
                            codex model is the family name split off its default, so that setup stores that).
  cross_critic.py check     runs the bundled quota script (baseline/files/scripts/codex_quota.py, the same file the
                            baseline places at ~/.claude/scripts/codex_quota.py) and returns its exit code: 0 calls
                            are possible, 2 anything else (fail-closed). Calling the tool itself is the caller's.
Exit: 0 done · 1 the user file is unreadable, a symbolic link, only the older name exists, or the write failed ·
2 usage or an invalid value for `set` · 3 `get` found no valid choice (ask the user).
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
QUOTA_SCRIPT = SCRIPTS.parent / "baseline" / "files" / "scripts" / "codex_quota.py"
SECTION = "cross-critic"
TOOL = "codex"
PROVIDERS = (TOOL, "claude", "none")
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
KEYS = ("provider", "model", "effort", "fallback-model", "fallback-effort", "asked")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
TOOL_EFFORT_RE = re.compile(r"^[a-z]{1,16}$")
HEADING_RE = re.compile(r"^#{1,2} ")
UNSET = "unset: ask the user"
EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_ASK = 0, 1, 2, 3
CHECK_TIMEOUT = 60  # the quota script stops itself after 20 s; this only guards against a hung interpreter


class Invalid(Exception):
    """A choice that cannot be used; the message is the reason."""


def load_rules_layer():
    spec = importlib.util.spec_from_file_location("devenv_cross_critic_rules_layer", SCRIPTS / "rules_layer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def user_path(home: Path | None) -> Path:
    return (Path(home) if home is not None else Path.home()) / ".claude" / "devenv.local.md"


# --- validation ----------------------------------------------------------------------------------------
def validate(values: dict) -> dict:
    """The choice with only the keys its provider uses. Raises Invalid."""
    provider = values.get("provider")
    if not provider:
        raise Invalid("provider missing")
    if provider not in PROVIDERS:
        raise Invalid(f"unknown provider {provider!r}")
    if provider == "none":
        return {"provider": "none"}
    out = {"provider": provider}
    model = values.get("model") or ""
    if not model:
        raise Invalid("model missing")
    if not MODEL_RE.match(model):
        raise Invalid(f"model not one name ({model!r})")
    out["model"] = model
    effort = values.get("effort") or ""
    if not effort:
        raise Invalid("effort missing")
    if provider == "claude" and effort not in CLAUDE_EFFORTS:
        raise Invalid(f"effort {effort!r} is not one of {', '.join(CLAUDE_EFFORTS)}")
    if provider == TOOL and not TOOL_EFFORT_RE.match(effort):
        raise Invalid(f"effort {effort!r} is not one lowercase word")
    out["effort"] = effort
    if provider != TOOL:
        return out
    fallback = values.get("fallback-model") or ""
    if not fallback:
        raise Invalid("fallback-model missing (a Claude model, or none)")
    if fallback != "none" and not MODEL_RE.match(fallback):
        raise Invalid(f"fallback-model not one name ({fallback!r})")
    out["fallback-model"] = fallback
    if fallback == "none":
        return out
    fallback_effort = values.get("fallback-effort") or ""
    if not fallback_effort:
        raise Invalid("fallback-effort missing")
    if fallback_effort not in CLAUDE_EFFORTS:
        raise Invalid(f"fallback-effort {fallback_effort!r} is not one of {', '.join(CLAUDE_EFFORTS)}")
    out["fallback-effort"] = fallback_effort
    return out


def line_of(choice: dict) -> str:
    return " ".join(f"{key}={choice[key]}" for key in KEYS if key in choice)


# --- get -----------------------------------------------------------------------------------------------
def load_cross_verify():
    """cross_verify.py by its path, read only when a command needs it (it loads this file)."""
    spec = importlib.util.spec_from_file_location("devenv_cross_critic_cross_verify", SCRIPTS / "cross_verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shown(home: Path | None, choice: dict) -> tuple[str, list[str]]:
    """(the line `get` and `set` print for a valid choice, warnings): a codex family name is printed as its newest
    release."""
    warns = []
    if choice["provider"] == TOOL:
        (model,), warns = load_cross_verify().model_names([choice["model"]], home)
        choice = {**choice, "model": model}
    return line_of(choice), warns


def get(home: Path | None) -> tuple[int, str, list[str]]:
    """(exit code, stdout line, stderr warnings)."""
    path = user_path(home)
    if not path.is_file():
        return EXIT_ASK, UNSET, []
    try:
        found = load_rules_layer().section_lines(path, SECTION)
    except (OSError, UnicodeDecodeError):
        return EXIT_FAIL, f"error: user rules file unreadable: {path}", []
    if not found:
        return EXIT_ASK, UNSET, []
    values, warns = {}, []
    for key, raw, _ in found:
        if key not in KEYS:
            warns.append(f"WARNING: cross-critic unknown key in {path}: {key}")
            continue
        if key in values:
            warns.append(f"WARNING: cross-critic {key} given twice in {path}; the last one is used")
        values[key] = raw
    try:
        choice = validate(values)
    except Invalid as exc:
        return EXIT_ASK, f"invalid: {exc}; ask the user", warns
    line, more = shown(home, choice)
    return EXIT_OK, line, warns + more


# --- set -----------------------------------------------------------------------------------------------
def section_spans(lines: list[str]) -> list[tuple[int, int]]:
    """(start, end) line indexes of every `## cross-critic` section outside fences. A section ends at the next
    `# ` or `## ` heading outside fences, or at the end of the file."""
    spans, start, fenced = [], None, False
    for i, ln in enumerate(lines):
        text = ln.rstrip("\r\n")
        if text.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or not HEADING_RE.match(text):
            continue
        if start is not None:
            spans.append((start, i))
            start = None
        title = text[3:].strip() if text.startswith("## ") else ""
        if re.match(r"^" + re.escape(SECTION) + r"\s*(?::|$)", title):
            start = i
    if start is not None:
        spans.append((start, len(lines)))
    return spans


def render(choice: dict, newline: str) -> list[str]:
    body = [f"## {SECTION}"] + [f"{key}: {choice[key]}" for key in KEYS if key in choice]
    body.append(f"asked: {date.today().isoformat()}")
    return [ln + newline for ln in body]


def write_choice(home: Path | None, choice: dict) -> tuple[int, str]:
    """(exit code, error line or empty)."""
    path = user_path(home)
    legacy = path.with_name("handoff-rules.local.md")
    if path.is_symlink():
        return EXIT_FAIL, f"cross_critic: {path} is a symbolic link; edit its ## {SECTION} section by hand"
    if not path.exists() and legacy.exists():
        return EXIT_FAIL, (f"cross_critic: only {legacy} exists; move its sections into {path.name} first "
                           f"(writing {path.name} now would hide them)")
    try:
        raw = path.read_bytes() if path.exists() else b""
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return EXIT_FAIL, f"cross_critic: cannot read {path}: {type(exc).__name__}"
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    new_section = render(choice, newline)
    spans = section_spans(lines)
    if spans:
        first_start, first_end = spans[0]
        while first_end > first_start + 1 and not lines[first_end - 1].strip():
            first_end -= 1  # blank lines after the section stay where they are
        out = lines[:first_start] + new_section
        last = first_end
        for start, end in spans[1:]:  # repeats are dropped with their trailing blank lines
            out += lines[last:start]
            last = end
        out += lines[last:]
        if lines and lines[-1].strip():
            while len(out) > 1 and not out[-1].strip():
                out.pop()  # a dropped repeat at the end leaves no blank tail the file did not have
    else:
        out = list(lines)
        if out and not out[-1].endswith(("\n", "\r")):
            out[-1] += newline
        if out:
            out.append(newline)
        out += new_section
    data = ("﻿" if bom else "") + "".join(out)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(data)
            if path.exists():
                shutil.copymode(path, tmp)
            else:
                os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    except OSError as exc:
        return EXIT_FAIL, f"cross_critic: cannot write {path}: {exc.strerror or type(exc).__name__}"
    return EXIT_OK, ""


def set_choice(home: Path | None, args) -> tuple[int, str, list[str]]:
    """(exit code, stdout line or stderr error, stderr warnings)."""
    given = {"provider": args.provider, "model": args.model, "effort": args.effort,
             "fallback-model": args.fallback_model, "fallback-effort": args.fallback_effort}
    try:
        choice = validate(given)
    except Invalid as exc:
        return EXIT_USAGE, f"cross_critic: {exc}", []
    extra = [key for key, value in given.items() if value is not None and key not in choice]
    if extra:
        return EXIT_USAGE, (f"cross_critic: {', '.join('--' + k for k in extra)} not used with provider "
                            f"{choice['provider']}" + (" and this fallback" if choice["provider"] == TOOL else "")), []
    code, error = write_choice(home, choice)
    return (code, error, []) if code else (EXIT_OK, *shown(home, choice))


# --- detect and check ----------------------------------------------------------------------------------
def detect() -> str:
    return f"{TOOL}=found" if shutil.which(TOOL) else f"{TOOL}=missing"


def check() -> int:
    if not QUOTA_SCRIPT.is_file():
        sys.stderr.write(f"ERROR: quota script missing: {QUOTA_SCRIPT}\n")
        return 2
    try:
        proc = subprocess.run([sys.executable, str(QUOTA_SCRIPT)], timeout=CHECK_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"ERROR: quota script did not finish: {type(exc).__name__}\n")
        return 2
    return 0 if proc.returncode == 0 else 2


def recommend() -> str:
    module = load_cross_verify()
    codex, claude = module.ENGINE_DEFAULTS[TOOL], module.ENGINE_DEFAULTS["claude"]
    return (f"recommend: {TOOL} model={module.FAMILY} effort={codex['effort']} \u00b7 "
            f"claude model={claude['model']} effort={claude['effort']}")


# --- CLI -----------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cross_critic.py", description="The user's cross critic choice")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("get", "detect", "recommend", "check"):
        sub.add_parser(name).add_argument("--home", help=argparse.SUPPRESS)
    setter = sub.add_parser("set")
    setter.add_argument("--home", help=argparse.SUPPRESS)
    setter.add_argument("--provider", required=True)
    setter.add_argument("--model")
    setter.add_argument("--effort")
    setter.add_argument("--fallback-model")
    setter.add_argument("--fallback-effort")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    home = Path(args.home) if args.home else None
    if args.command == "get":
        code, line, warns = get(home)
        for warn in warns:
            sys.stderr.write(warn + "\n")
        sys.stdout.write(line + "\n")
        return code
    if args.command == "set":
        code, line, warns = set_choice(home, args)
        for warn in warns:
            sys.stderr.write(warn + "\n")
        (sys.stderr if code else sys.stdout).write(line + "\n")
        return code
    if args.command == "detect":
        sys.stdout.write(detect() + "\n")
        return EXIT_OK
    if args.command == "recommend":
        sys.stdout.write(recommend() + "\n")
        return EXIT_OK
    return check()


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("cross_critic.py", main) if usage_log else main())
