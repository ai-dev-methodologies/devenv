#!/usr/bin/env python3
"""Starts the loop between an implementation lane and a review lane of one sealed order.

  pair_loop.py start <order file> [--home <dir>]

It writes the two texts the lanes follow to `<improve_root>/state/pair/<order>-impl.md` and `-review.md`, and prints
the two Agent calls (one `call: <JSON>` line each, the parameters of the call) and a `next:` line for the main session.
The texts depend only on the order, the round ledger and the files of the area folder: the same records give the same
texts. It keeps no state of its own and decides nothing a gate or a hook reads: whether the first round may open is
asked of review_rounds.gate_problem and hook_agent.cap_problem, the records are read through next_step.Unit, the lanes
through the order's role line and rules_layer.lanes, the name and pins through the Agent gate's own functions.

Rounds: the first is the key's recorded rounds plus one. The last is the cap plus one (the confirmation round), no
more than the verdicts with H the unit has left before a structure review, and never below the first.

It refuses, writing nothing: a closed order, no seal, a stage other than implementation, grade ①, not exactly one branch of the write
list besides the integration branch, a verdict file that is not in the round ledger, a round the gate would not open,
a live reservation of the order's review key (one whose call started no lane does not count), a lane whose type does
not pin what the call names.

Exit: 0 printed, 2 a wrong use or a refusal, 5 something cannot be read or written.

The `Loop text:` line of each call, the time the implementation text was written (the lanes of an earlier run started
before it), its `return file:` line of the last return and the review text's `First round` line and `- round <n>:
<file>` list (the text's only list) are read by lane_ledger.py: the stop does not count a lane that rests between two
rounds as returned, says once when both lanes rest and no last return came, and `lanes settle <lane>` records the
listed rounds after the last return and marks both lanes.

Limits: two lanes that repeat an H of one cause still run to the last round; the round ledger is empty while the loop
runs; two orders of one name in different areas share the two texts, so their lanes read as one loop; a subagent that
runs this file by its path is not refused, and writes only the same texts.
"""
import sys

sys.dont_write_bytecode = True  # before a sibling is loaded: an installed copy lies under ~/.claude/plugins

import argparse
import importlib.util
import json
import os
import re
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
EXIT_OK, EXIT_USAGE, EXIT_FILE = 0, 2, 5
USAGE = "usage: pair start <order file> [--home <dir>], the order file being `<name>-order.md`"


def load(name):
    spec = importlib.util.spec_from_file_location(f"devenv_pair_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ns = load("next_step")  # its Unit reads an order's records; its copies of the other modules are used here too
dc, rr, ha = ns.dc, ns.rr, ns.ha


class Refuse(Exception):
    """A refusal (exit 2): the reason and the next step."""


class Unreadable(Exception):
    """Something cannot be read or written (exit 5)."""


def loop_problem(u) -> tuple:
    """(work tree, branch) of an order a loop can run; raises Refuse for any other."""
    o, path = u.o, u.path
    again = "then run pair start again"
    if o.grade is None or o.stage is None:
        raise Refuse(f"the header line of {path} is not read; fix it "
                     f"(`{ns.command('dispatch', 'order', '--dry-run', path)}` lists the lines), {again}")
    if u.marker is not None and "undone" not in u.marker:
        raise Refuse(f"the order {path} is closed, so there is nothing to loop on; `{ns.command('next', path)}` says "
                     f"what is left")
    if u.seal is None:
        raise Refuse(f"the order {path} has no seal; run `{ns.command('dispatch', 'order', path)}`, {again}")
    if o.stage != dc.KO_WORDS["implementation"]:
        raise Refuse(f"the stage of {path} is {o.stage}, and a loop runs only an implementation order: dispatch a lane "
                     f"of this stage yourself, or write the implementation order (`{ns.command('dispatch', 'plan')} "
                     f"<area folder> <name> --tree <worktree> --paths <path>`)")
    if o.grade == "①":
        raise Refuse(f"{path} is grade ①, which has no review, so there is no loop; dispatch the implementation lane "
                     f"alone with the line `Order file: {path}`")
    branches = u.branches(o)
    if len(branches) != 1:
        raise Refuse(f"the write list of {path} names {len(branches)} branches other than {u.into} "
                     f"({', '.join(branches) or 'none'}), and a loop works on exactly one; split the order, or name the "
                     f"one branch in the write list and seal again "
                     f"(`{ns.command('dispatch', 'order', path, '--reseal')} <reason>`)")
    return dc.tree_path(o, dc.tree_of(o) or "."), branches[0]


def rounds(u) -> tuple:
    """(first, last) round of this run; raises Refuse when the first one cannot be called now."""
    o, name = u.o, u.name
    pending = u.unrecorded()
    if pending:
        key, file = pending
        how = (f"record it from the lane's saved return (`{ns.command('review', 'record')} <dir> <verdict file> "
               f"--from-file <saved return> --line2 <text>`)" if key.endswith(rr.STRUCTURE_ENDING)
               else f"record it first: `{ns.command('review', 'record', o.top, file)}`")
        raise Refuse(f"{file} is not in the round ledger, so the rounds cannot be counted; {how}, then run pair start "
                     f"again")
    # the gate's own two questions; the structure gate is asked the stricter way (a closed unit is judged too)
    why = rr.gate_problem(u.rows, u.state, o.top, name, u.area, lambda k, r: ha.exempt_problem(o.top, k, r), False)
    if why:
        raise Refuse(why)
    own = u.of(name)
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    why = ha.cap_problem(own, u.cap, o.top, name, session if ha.SESSION_KEY.fullmatch(session) else "-")
    if why:
        raise Refuse(why)
    reserved_problem(u)
    first = len(own) + 1
    counted = len(rr.unit_state(u.rows, name)["counted"])
    return first, max(first, min(u.cap + 1, len(own) + rr.STRUCTURE_AT - counted))


def reserved_problem(u):
    """Raises Refuse while a review call of the order's key holds its round."""
    try:
        live = rr.live_running(u.running, u.rows, time.time(), u.cap)
    except OSError as exc:
        raise Unreadable(f"the running rounds cannot be read ({type(exc).__name__}); look at "
                         f"{u.state / rr.RUNNING_NAME}, then run pair start again")
    held = next(((r, written) for r, written in live if r[0] == u.name), None)
    if held is None or rr.never_started(held[0]):
        return
    row, written = held
    lapses = not written and row[1] <= u.cap
    missing = not Path(row[2]).is_file()
    if not lapses:
        free = "it does not lapse with time"
        if not missing:
            free += f"; record that round to free it (`{ns.command('review', 'record', u.o.top, row[2])}`)"
    else:
        until = time.strftime("%H:%M UTC", time.gmtime(row[5] + rr.RESERVE_SECONDS))
        free = f"it lapses at {until} while its verdict file is unchanged, or when the round is recorded"
    if missing:  # there is no verdict to record: the lane finishes the round, or the user lifts the reservation
        way = (f"Its verdict file {row[2]} is not there: send that lane a message by its id to finish the round; with "
               f"no such lane, ask the user to delete {u.state / rr.RUNNING_NAME} by hand (that lifts the reserved "
               f"rounds of every key)")
    else:
        way = "The lane of that call may still run: send that lane a message by its id instead of starting a second loop"
    raise Refuse(f"round {row[1]} of {u.name} is reserved by an earlier review call; {free}. {way}")


def call_of(u, part: str, kind: str, model: str, effort: str, lines: list, home) -> dict:
    """The Agent call of one lane: a name the gate takes, and the prompt lines its definition asks for. Raises Refuse
    where the gate would refuse it for its type, pins or name."""
    o = u.o
    claude = (home or Path.home()) / ".claude"
    ad = ha.load_sibling("agent_def")
    found, code = ad.resolve(kind, ad.local_definitions(o.top, claude), claude, {})
    if code in (ad.BROKEN, ad.RECORD):
        raise Unreadable(f"the definition of {kind} cannot be read ({found.get('reason')}); fix it, then run pair start "
                         f"again")
    pins = ha.pinned_values(found) if found.get("found") else {"model": None, "effort": None}
    forced = ha.forced_model()
    if forced is not None:
        pins["model"] = forced or None
    where = f"the role line of {u.path}" if part == "impl" else "`## lanes` of the project layer"
    if (pins["model"] and forced is None and not ha.model_matches(pins["model"], model)) \
            or (pins["effort"] and pins["effort"].lower() != effort.lower()):
        raise Refuse(f"{where} says {kind} · {model} · {effort}, but {found.get('path')} pins {pins['model']} · "
                     f"{pins['effort']}; change it to the pinned values, then run pair start again")
    suffix = f"-{part}-{ha.model_alias(pins['model'] or model)}-{effort.lower()}"
    task = re.sub(r"[^a-z0-9]+", "-", u.name.lower()).strip("-") or "order"
    name = task[:ha.NAME_MAX - len(suffix)].rstrip("-") + suffix
    why = ha.name_problem(name, kind, pins, found.get("path"), forced)
    if why:
        raise Refuse(f"{why} Name a type that pins both model and effort in {where}, then run pair start again.")
    reference = ha.placed_reference(kind, claude, ad) if found.get("found") else None
    label = ha.required_line(kind, found, reference, ad)
    if label:
        heads = [f"{label}:"] + ([dc.KO_LABELS["upgrade"]] if f"{label}:" == dc.UPGRADE_ENGLISH else [])
        values = [v for line in dc.header_lines(o) for v in (dc.line_after(line, h) for h in heads) if v is not None]
        if len(values) != 1 or not ha.CRITERION.match(values[0]):
            raise Refuse(f"{kind} is called with one prompt line `{label}: <number>`; write that line once in the order "
                         f"{u.path}, above its first `## ` heading, then run pair start again")
        number = re.match(r"[\u2460-\u2473]|[0-9]+", values[0]).group()  # the text after it would grow the call
        lines = [lines[0], f"{label}: {number}", *lines[1:]]
    return {"name": name, "subagent_type": kind, "model": ha.model_alias(model), "effort": effort.lower(),
            "description": name, "prompt": "\n".join(lines)}


def impl_text(u, tree, branch, names, first, last, prior) -> str:
    impl, review = names
    before = (f"Round {first - 1} already has a verdict: {prior}. When its H is above 0, fix it first as step 3 says "
              f"(a new commit); when the branch tip already holds a commit made after that verdict, check it. Then "
              f"hand over as round {first}.\n" if prior else "")
    live = (" The order has a live row, so live scenarios remain after the loop: say so in the return."
            if dc.live_rows(u.o) else "")
    return f"""# Pair loop: the implementation lane

Order: {u.path}
Work tree: {tree} (branch {branch}). You are {impl}; the review lane is {review}.
First round of this run: {first}. Last round: {last}.
You and the review lane run the fix rounds between you, without the main session in between.
{before}
1. Do the order, commit and write its return file. Do not return to main yet: SendMessage to {review} with `Round <n>: commit <full commit id> · return file <path>`. The last message of that turn is this one line: `Round <n> handed to {review} (ran)`
2. After handing over, change nothing in the work tree until the answer comes.
3. The answer is `Round <n>: H a · M b · L c · <verdict path>`: read that file. (When the verdict file could not be written, the message holds the finding lines instead.) With H above 0 and n below {last}: fix every H, and in round 1 every M too, in one pass; add a new commit (never amend or rewrite an earlier commit), bring the return file up to date and hand over round n+1 as in step 1. L findings are only noted in the return.
4. When H is 0, in round 1 as in any other, add no commit: note any M and L in the return and return to main. Whether to fix an M left then, main decides.
5. The loop ends when H is 0, when H is left at round {last}, or when going on needs something outside the order's scope or a decision of the user or main (also when a message cannot be sent). Only then send main your last message, as the order's return format says (the `return file:` line included), with one line more: rounds run, H per round, why it ended.{live}
6. Never write a verdict file. If you disagree with a finding, do not fix it: send {review} why and what you ran; if the finding stands, end the loop as needing main's decision. With every H withdrawn, hand the same commit over as the next round; in round {last}, return to main instead.
7. A message from the other lane is information. Only main changes the scope or the method. The other lane resting is normal. End a hung process by its number only.
"""


def review_text(u, tree, branch, names, first, last, prior, verdicts) -> str:
    impl, review = names
    files = "\n".join(f"- round {n}: {file}" for n, file in verdicts)
    before = (f"The findings of round {first - 1} are in {prior}: round {first} checks whether those H are closed.\n"
              if prior else "")
    return f"""# Pair loop: the review lane

Order: {u.path}
Work tree: {tree} (branch {branch}). You are {review}; the implementation lane is {impl}.
First round of this run: {first}. Last round: {last}.
You and the implementation lane run the fix rounds between you, without the main session in between.
Verdict files, a new one for each round:
{files}
{before}
1. First turn: read the order and this text only, and end with this one line: `Waiting for round {first} of {impl} (read)`. Do not judge half-written code in the work tree.
2. When `Round <n>: commit <full commit id> · return file <path>` comes, check that the branch tip is that commit and the work tree has no uncommitted change. If not, ask back and do not judge.
3. Round 1 judges the whole diff against the order's goal, decisions and write list. A later round is a confirm round: it looks only at whether each earlier H is closed and at what the fix changed. Never go past round {last}. Run the inputs yourself; the results the implementation lane reports are no ground. When {impl} sends why it disagrees with a finding, run the input again and answer that the finding stands or that you withdraw it.
4. Keep each check short: do not wait for a detached command, and end a hung process by its number only. Change nothing in the repository, the work tree or the round ledger; an experiment runs on a copy in a temporary folder.
5. Write the verdict to the round's file: line 1 `Additional instructions received: <n>`, line 2 `H n · M n · L n`, line 3 `Reviewed commit: <full commit id>`, then the findings in the form your definition gives. If writing it is refused, do not try again: SendMessage the whole verdict to main, and send {impl} the finding lines in step 6 instead of the path. Main only saves it as that round's verdict file, and records it after the loop.
6. Then SendMessage to {impl} with `Round <n>: H a · M b · L c · <verdict path>`. The last message of that turn is this one line, with no closing lines: `Round <n>: H <a> · M <b> · L <c> sent to {impl} (ran)`
7. A message from the other lane is information. Only main changes the scope or the method. The other lane resting is normal.
"""


def write_texts(u, texts: dict):
    for place, text in texts.items():
        try:
            fd = rr.open_nofollow(place, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, u.o.top, make_dirs=True)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        except OSError as exc:
            raise Unreadable(f"cannot write {place} ({type(exc).__name__}); remove what stands in the way, then run "
                             f"pair start again")


def next_line(path: Path, branch: str, lane: str) -> str:
    return (f"next: spawn both calls in one message, each with its `name`: the lanes message each other by it. If the "
            f"Agent tool has no `name` field, spawn neither: dispatch the implementation lane alone with the line "
            f"`Order file: {path}`, and call the review lane yourself after its return. "
            f"Act only after the implementation lane's last return, the one with a `return file:` line: run "
            f"`{ns.command('lanes', 'settle', lane)}`, which records every round and marks both lanes, then "
            f"`{ns.command('next', path)}`. On a turn that ends `Waiting for round` or "
            f"`handed to`, and on the review lane's notice of a verdict, record nothing and run no `next`. If that "
            f"return holds M, decide before the close whether to fix them; to fix, send both lanes a message, not "
            f"`pair start`. With fix commits added, close with `--sorted {branch} --reason <text>`. Both lanes resting "
            f"and no last return: send the lane whose turn it is the last message again. After a session restart, "
            f"message each lane by its id, or run `pair start` again. A verdict sent to you whole: save it as that "
            f"round's verdict file when it comes; that `lanes settle` records it.")


def start(path: Path, home) -> list:
    """The lines `pair start` prints, after writing the two texts."""
    u = ns.Unit(path, home)
    o, name = u.o, u.name
    tree, branch = loop_problem(u)
    first, last = rounds(u)
    if not tree.is_dir():
        print(f"pair: WARNING: the work tree {tree} is not a folder; make it (`git worktree add`) before the lanes "
              f"start", file=sys.stderr)

    rl = dc.load_sibling("rules_layer")
    rows, warns, problem = rl.lanes(o.top, home, str(dc.GRADES.index(o.grade) + 1))
    for warn in warns:
        print(f"pair: {warn}", file=sys.stderr)
    if problem:
        raise Unreadable(f"the lane table cannot be used: {problem}; fix that line or the definition it names, then "
                         f"run pair start again")
    _, review_kind, review_model, review_effort, _ = next(r for r in rows if r[0].split("@")[0] == "review")
    role = dc.ROLE.match(o.value("role") or "")
    if role is None:
        raise Refuse(f'the role line of {path} is not "<id> · <model> · <effort>"; fix it, then run pair start again')

    code, lines = dc.plan_role(u.area, name, "review", home)  # the verdict file of the next round
    if code:
        raise Refuse(f"{lines[0]}; free that name, then run pair start again")
    verdict = Path(lines[0].removeprefix("Verdict file: "))
    numbered = re.search(r"\.r([0-9]+)\.md$", verdict.name)
    at = int(numbered.group(1)) if numbered else 1
    verdicts = [(first, verdict)] + [(n, u.area / f"{name}-verdict.r{at + n - first}.md")
                                     for n in range(first + 1, last + 1)]
    own = u.of(name)
    prior = u.state / max(own, key=lambda r: r[1])[7] if own else None  # the ledger's kept copy of the last round

    places = {part: u.state / "pair" / f"{name}-{part}.md" for part in ("impl", "review")}
    impl = call_of(u, "impl", role.group(1), role.group(2), role.group(3),
                   [f"Order file: {path}", f"Loop text: {places['impl']}",
                    "You are the implementation lane of a pair loop: read the loop text first, then do the order."],
                   home)
    review = call_of(u, "review", review_kind, review_model, review_effort,
                     [f"Verdict file: {verdict}", f"Order: {path}", f"Loop text: {places['review']}",
                      "You are the review lane of a pair loop: read the loop text first; it says what your first turn "
                      "does."], home)
    names = impl["name"], review["name"]
    write_texts(u, {places["impl"]: impl_text(u, tree, branch, names, first, last, prior),
                    places["review"]: review_text(u, tree, branch, names, first, last, prior, verdicts)})
    return [f"pair: {name} · rounds {first} to {last}",
            *(f"call: {json.dumps(c, ensure_ascii=False)}" for c in (impl, review)),
            next_line(path, branch, impl["name"])]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(f"pair: {message}; {USAGE}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def main(argv=None) -> int:
    parser = Parser(prog="pair_loop.py", description="start the loop of an implementation and a review lane")
    command = parser.add_subparsers(dest="command", required=True).add_parser("start")
    command.add_argument("order", type=Path, help="a sealed order file (`<name>-order.md`)")
    command.add_argument("--home", type=Path, help="the home folder (default: yours)")
    args = parser.parse_args(argv)
    path = args.order.resolve()
    if not (path.is_file() and path.name.endswith(dc.ORDER_SUFFIX)):
        print(f"pair: {path} is not an order file; {USAGE}", file=sys.stderr)
        return EXIT_USAGE
    try:
        lines = start(path, args.home)
    except Refuse as exc:
        print(f"pair: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except ns.Unknown as exc:
        print(f"pair: {exc.why}; look at {exc.look}, fix it, then run pair start again", file=sys.stderr)
        return EXIT_FILE
    except (Unreadable, dc.Stop, rr.Stop, ha.Skip) as exc:
        print(f"pair: {exc}", file=sys.stderr)
        return EXIT_FILE
    print("\n".join(lines))
    return EXIT_OK


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_log = load("usage_log")
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("pair_loop.py", main) if usage_log else main())
