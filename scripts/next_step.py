#!/usr/bin/env python3
"""The one next step of an order, read from the records the engine writes.

  next_step.py <order file | area folder> [--home <dir>]

For an order it prints at most three lines. The first is one of `next: <command or line>`, `wait: <lane>, sent <time>`,
`main: <what to decide>`, `done`, or `cannot tell: <why>; look at <file>`; then `why:`, then `note:` when there is one.
For an area folder (a folder right under records_root) it prints one line per open order (sealed and not closed, or a
draft with a recorded round or a lane record), the drafts and orders whose file did not change for STALE_DAYS days
named in one line (but no draft the registry records as Completed or Superseded), and one fixed line about lanes. It
reads only: the registry, the verdict files, the rounds, the seal, the closed marker, the lane record, this session's
lanes and the outside runner's ledger, each through the function that already reads it where there is one; it
decides nothing a gate or a hook reads. Output holds fixed engine words, names, paths and times, never an order's text.
The only thing it leaves is the usage record line of developer mode (usage_log.py).

Exit: 0 an answer (`cannot tell` too), 2 a wrong argument, 3 the settings cannot be read.

Limits: a fix sent by message is seen only while its lane runs in this session; a lane sent without an order file is in
no record this command reads; a decision not to merge a branch is in no file.
"""
import sys

sys.dont_write_bytecode = True  # before a sibling is loaded: an installed copy lies under ~/.claude/plugins

import argparse
import calendar
import contextlib
import functools
import importlib.util
import os
import re
import shlex
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
EXIT_OK, EXIT_USAGE, EXIT_CONFIG = 0, 2, 3
STALE_DAYS = 3
ROLE_OF = (("-judge", "judge"), ("", "review"))  # a verdict key's ending, its `dispatch plan --role`
NOT_SEEN = "a fix sent by message is seen only while its lane runs in this session"
EARLIER = ("a lane of an earlier session: send it a message; if its transcript is not found, dispatch it again with the "
           "same line")


def load(name):
    spec = importlib.util.spec_from_file_location(f"devenv_next_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dc, rr, ha, ll, xv = (load(n) for n in ("dispatch_check", "review_rounds", "hook_agent", "lane_ledger",
                                        "cross_verify_run"))


class Unknown(Exception):
    """A record that cannot be read: (why, the file to look at)."""

    def __init__(self, why, look):
        super().__init__(why)
        self.why, self.look = why, look


def seconds(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))


def when(value):
    return time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(value))


def command(*words):
    return " ".join([dc.ENTRY, *(shlex.quote(str(w)) for w in words)])


def answer(first, why=None, *notes):
    return first, why, [n for n in notes if n]


@contextlib.contextmanager
def quiet_children():
    """The order check can start the exemption check as a process of its own: it adds no usage line and no bytecode."""
    old = {k: os.environ.get(k) for k in ("DEVENV_USAGE_LOG", "PYTHONDONTWRITEBYTECODE")}
    os.environ.update(DEVENV_USAGE_LOG="off", PYTHONDONTWRITEBYTECODE="1")
    try:
        yield
    finally:
        for key, value in old.items():
            os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)


class Session:
    """This session's lanes (lane_ledger reads them); `missing` names why they are not read."""

    def __init__(self, home, top):
        self.lanes, self.missing = [], None
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        if not ll.SESSION_ID.fullmatch(sid):
            self.missing = "no session id, so this session's lanes are not read"
            return
        try:
            folder, transcript = ll.find_session(home, sid)
            cwd = ll.session_cwd(transcript) or top
            settings = ll.load_settings(cwd, home)[0]
            self.lanes = ll.Context(sid, cwd=cwd, root=home / ".claude" / "state", home=home, settings=settings,
                                    session_dir=folder, transcript=transcript).lanes
        except (OSError, ValueError, ll.LedgerError):
            self.missing = "this session's lanes cannot be read"

    def lane(self, name):
        return ll.lane_match(self.lanes, name, steps=("name", "prefix"))[0]


@functools.lru_cache(maxsize=None)
def session_of(home, top):
    """One read of this session's lanes for every order of a call."""
    return Session(home, top)


class Unit:
    """The records of one order."""

    def __init__(self, path, home):
        self.path, self.home = path, home
        try:
            self.o = o = dc.Order(path, home)
        except dc.Stop as exc:
            if "cannot read" in str(exc):
                raise Unknown("the order cannot be read", path)
            raise
        dc.check_header(o, [])
        self.name = o.name
        self.area = o.area or path.resolve().parent
        self.state = o.improve / rr.STATE_PART
        self.seals = o.improve.joinpath(*dc.SEAL_PARTS)
        seal_file = self.seals / f"{self.name}.json"
        self.seal = dc.read_seal(seal_file)
        if self.seal == "broken":
            raise Unknown("the seal cannot be read", seal_file)
        if self.seal is not None:
            if o.area is None:
                raise Unknown("the header line cannot be read", path)
            if self.seal.get("area") != str(o.area):
                raise Unknown("the seal belongs to another area", seal_file)
        marker = self.seals / f"{self.name}.closed"
        self.marker = dc.marker_of(marker) if marker.exists() else None
        if self.marker == {}:
            raise Unknown("the closed marker cannot be read", marker)
        if dc.last_close_fail(self.seals, self.name) == -1:
            raise Unknown("the close-fail record cannot be read", self.seals / f"{self.name}{dc.CLOSE_FAIL}")
        ledger = self.state / rr.LEDGER_NAME
        try:
            self.rows = rr.read_rows(ledger, o.top)
            self.running = rr.read_running(self.state, o.top)
            lanes = rr.read_text(self.state / ha.LANES_NAME, o.top) or ""
        except rr.Stop as exc:
            raise Unknown(exc.reason, ledger)
        self.lanes = []  # (name, sent, [(kind, path)]) of the lane record; a broken line is left out
        for line in lanes.split("\n"):
            cells = line.split("\t")
            if len(cells) > 2 and rr.UTC_RE.fullmatch(cells[1]):
                targets = [c.partition("=")[::2] for c in cells[2:]]
                self.lanes.append((cells[0], seconds(cells[1]), targets))
        try:
            self.cap = rr.rounds_cap(*rr.layer_files(self.area, home), self.area)[0]
        except (OSError, UnicodeDecodeError) as exc:
            raise Unknown(f"the rules file cannot be read ({type(exc).__name__})", self.area)
        self._into = None

    # --- reading ------------------------------------------------------------------------------------------
    @property
    def session(self):
        return session_of(self.home or Path.home(), self.o.top)

    @property
    def into(self):
        """The integration branch: the one the main worktree is on."""
        if self._into is None:
            self._into = dc.branch_of(self.o.top)
            if self._into is None:
                raise Unknown("the main worktree is on no branch", self.o.top)
        return self._into

    def of(self, key):
        return [r for r in self.rows if r[0] == key]

    def last(self, key):
        """The (row, time) of the key's last round, or (None, 0)."""
        found = self.of(key)
        if not found:
            return None, 0
        row = max(enumerate(found), key=lambda p: (p[1][1], p[0]))[1]
        return row, seconds(row[6])

    def judged(self, row):
        """When the verdict of a ledger row was there: the last write of its file or the record time, the earlier. A
        round is recorded some time after its verdict, and a fix committed in between is a fix."""
        at = seconds(row[6])
        name = re.compile(re.escape(row[0]) + r"-verdict(\.r[0-9]+)?\.md")
        written = [p.stat().st_mtime_ns // 10 ** 9 for p in self.area.iterdir()
                   if name.fullmatch(p.name) and p.is_file() and rr.file_digest(p) == row[5]]
        return min(at, max(written, default=at))

    def order_lanes(self, name=None):
        wanted = str(self.area / f"{name or self.name}{dc.ORDER_SUFFIX}")
        return [(n, t) for n, t, targets in self.lanes
                if any(k == "order" and Path(v).resolve() == Path(wanted).resolve() for k, v in targets)]

    def key_lanes(self, key):
        return [(n, t) for n, t, targets in self.lanes
                if any(k == "verdict" and Path(v).parent.resolve() == self.area.resolve() and rr.key_of(v) == key
                       for k, v in targets)]

    def reservation(self, key):
        """(round, time it lapses or None) of a live reservation of `key`, or None."""
        now = time.time()
        try:
            live = rr.live_running(self.running, self.rows, now, self.cap)
        except OSError:
            return None
        for r, _ in live:
            if r[0] == key:
                return r[1], (r[5] + rr.RESERVE_SECONDS if r[1] <= self.cap else None)
        return None

    def lapse_note(self, key):
        held = self.reservation(key)
        if held is None:
            return None
        rnd, at = held
        return f"round {rnd} of {key} is reserved" + (f" until {when(at)}" if at else " and does not lapse")

    # --- waiting ------------------------------------------------------------------------------------------
    def working(self, entries, since):
        """A `wait` for a lane of `entries` that this session runs on a prompt after `since`, or None."""
        for name in dict.fromkeys(n for n, _ in entries):
            lane = self.session.lane(name)
            if lane is None or lane["state"] != ll.RUNNING:
                continue
            prompt = ll.last_prompt(lane) or lane["started"] or 0
            if prompt > since:
                return answer(f"wait: {dc.one_line(name)}, sent {when(max(t for n, t in entries if n == name))}",
                              f"the lane runs on a prompt of {when(prompt)}")
        return None

    def waiting(self, entries, since, key=None):
        """The answer for a lane sent for `entries` after `since` with nothing recorded since, or still running on a
        later prompt; None when there is none. `key`: the review key, for its reservation."""
        note = self.lapse_note(key) if key else None
        found = self.working(entries, since)
        if found:
            return answer(found[0], found[1], note)
        sent = max((e for e in entries if e[1] >= since), key=lambda e: e[1], default=None)
        if sent is None:
            return None
        name, at = sent
        first = f"wait: {dc.one_line(name)}, sent {when(at)}"
        lane = self.session.lane(name)
        if lane is None:
            return answer(first, "no file of it yet", "; ".join(n for n in (self.session.missing or EARLIER, note) if n))
        if lane["state"] == ll.RETURNED:
            return answer(f"next: {command('lanes', 'return', name)}",
                          f"{dc.one_line(name)} returned and wrote no file", note)
        stale = "its transcript has not changed; read it before waiting longer" if lane["state"] == ll.STALE else None
        return answer(first, "no file of it yet", "; ".join(n for n in (stale, note) if n))

    def outside(self, key):
        """('open' | 'completed', time) of the outside runner's attempt for the key's next round, or None."""
        rnd = len(self.of(key)) + 1
        stem = key if rnd == 1 else f"{key}-r{rnd}"
        folder = self.area / rr.XV_AREA
        try:
            records = xv.ledger_read(folder, stem)
        except xv.LedgerError:
            raise Unknown("the outside runner's ledger cannot be read", xv.ledger_file(folder, stem))
        starts, state = {}, None
        for r in records:
            if r.get("stage") != f"S{rr.XV_STAGE}" or r.get("lane") != xv.TOOL:
                continue
            label, kind = r.get("attempt"), r.get("kind")
            if kind == "attempt-start":
                starts.setdefault(label, []).append(r.get("time"))
            elif kind in ("attempt-end", "abandoned") and starts.get(label):
                starts[label].pop()
            if kind == "attempt-end" and r.get("outcome") == "completed":
                state = ("completed", r.get("time"))
        opened = [t for group in starts.values() for t in group]
        return state or (("open", opened[-1]) if opened else None)

    def judge_answer(self, key):
        """The answer for an outside judgment that runs or waits to be recorded, or None."""
        found = self.outside(key)
        if found is None:
            return None
        rnd = len(self.of(key)) + 1
        verdict = self.area / (f"{key}-verdict.md" if rnd == 1 else f"{key}-verdict.r{rnd}.md")
        if found[0] == "open":
            return answer(f"wait: outside judgment {key}, sent {str(found[1])[:16]}Z",
                          "the runner's attempt is open")
        return answer(f"next: {command('review', 'record', self.o.top, verdict)}",
                      "the outside runner answered and the round is not recorded")

    # --- the rules ----------------------------------------------------------------------------------------
    def goal_keys(self):
        """[review keys of the goal verdicts the prior line names]."""
        out = []
        for text in re.findall(r"`([^`]+)`", self.o.value("prior") or ""):
            name = Path(text).name
            if dc.GOAL_VERDICT.fullmatch(name) and not name.startswith(dc.MAIN_NOTE_PREFIX):
                out.append(rr.key_of(Path(name)))
        return list(dict.fromkeys(out))

    def keys(self):
        """The review keys this order's records count: its own and, before the seal, its goal review's."""
        own = [self.name + ending for ending in ("", "-goal", "-judge", rr.STRUCTURE_ENDING)]
        return list(dict.fromkeys(own + (self.goal_keys() if self.seal is None else [])))

    def unrecorded(self):
        """(key, path) of the unrecorded verdict file with the smallest round, or None."""
        try:
            names = os.listdir(self.area)
        except OSError as exc:
            raise Unknown(f"the area folder cannot be read ({type(exc).__name__})", self.area)
        found = []
        for order, key in enumerate(self.keys()):
            rows = self.of(key)
            shas = {r[5] for r in rows}
            for name in names:
                if not name.endswith(".md") or "-verdict" not in name or rr.key_of(Path(name)) != key:
                    continue
                numbered = re.search(r"\.r([0-9]+)\.md$", name)
                rnd = int(numbered.group(1)) if numbered else 1
                path = self.area / name
                try:
                    if rnd > len(rows) and path.is_file() and rr.file_digest(path) not in shas:
                        found.append((rnd, order, key, path))
                except OSError:
                    raise Unknown("a verdict file cannot be read", path)
        return min(found)[2:] if found else None

    def has_row(self):
        heads = dc.registry_heads(self.area)
        return self.name in heads or f"{self.name}-order" in heads

    def branches(self, order):
        """The write list's branch items other than the integration branch (asked for only when there is one)."""
        found = dc.branches_of(dc.fragments(order))
        return sorted(found - {self.into}) if found else []

    def unmerged(self, order):
        """The branches of `order` whose tip is not in the integration branch."""
        out = []
        for name in self.branches(order):
            tip = dc.branch_tip(self.o.top, name)
            if tip and dc.git_out(self.o.top, "merge-base", "--is-ancestor", tip, self.into) is None:
                out.append(name)
        return out

    def merged_by_a_merge(self, order):
        """True when every branch tip of `order` is in the integration branch off its first-parent line: merged, not a
        branch that was only just made."""
        line = dc.git_out(self.o.top, "rev-list", "--first-parent", self.into)
        if line is None:
            raise Unknown("git cannot list the integration branch", self.o.top)
        tips = [dc.branch_tip(self.o.top, b) for b in self.branches(order)]
        return bool(tips) and not self.unmerged(order) and not any(t and t in line.split() for t in tips)

    def dependency(self):
        """The wait for an order the prior line names that is not done, or None; and whether it names one."""
        named = False
        for text in re.findall(r"`([^`]+)`", self.o.value("prior") or ""):
            path = dc.under_top(self.o, text)
            if not path.name.endswith(dc.ORDER_SUFFIX) or path.name == self.path.name:
                continue
            named = True
            if not path.is_file():
                raise Unknown("an order the prior line names is not there", path)
            other = Unit(path, self.home)
            closed = other.marker is not None and "undone" not in other.marker
            if closed:
                if other.branches(other.o) and self.unmerged(other.o):
                    return answer(f"wait: {other.name} merge", "it is closed and its branch is not in "
                                  f"{self.into}"), named
            elif not self.merged_by_a_merge(other.o):
                return answer(f"wait: {other.name}, open", "the prior line names it and it is not closed"), named
        return None, named

    def gate(self):
        """The structure gate's next step, or None when it lets a call of this order through."""
        def decided(key, rnd):
            return ha.exempt_problem(self.o.top, key, rnd)

        if rr.gate_problem(self.rows, self.state, self.o.top, self.name, self.area, decided, False) is None:
            return None
        note = self.area / f"{dc.MAIN_NOTE_PREFIX}{self.name}.md"
        text = dc.read_text_or_none(note)
        state = rr.unit_state(self.rows, self.name, text)
        if state["standing"]:
            since = max(self.last(k)[1] for k in self.keys())
            key = state["unit"] + rr.STRUCTURE_ENDING
            return self.waiting(self.key_lanes(key), since, key) or answer(
                f"next: {command('dispatch', 'plan', self.area, self.name, '--role', 'structure')}",
                f"{len(state['counted'])} verdicts with H stand")
        if not state["chosen"]:
            return answer(f"main: write the chosen option line in {note}", "the structure verdict is recorded and no "
                          f"line `{rr.KO_STRUCTURE['chosen']} ...` names its option")
        return answer(f"main: the structure review of {state['unit']} needs the user's decision",
                      f"it stood {state['structures']} times")

    def cap_refusal(self, key):
        """The answer when the next round of `key` needs the user's yes, or None."""
        own = self.of(key)
        if ha.cap_problem(own, self.cap, self.o.top, key, "-") is None:
            return None
        return answer(f"main: round {len(own) + 1} of {key} needs the user's yes (exempt-record), else carry the open "
                      f"findings to the user", f"the cap is {self.cap} and no exemption is recorded")

    def draft(self):
        """The next step of an order with no seal."""
        o = self.o
        waited, named = self.dependency()
        if waited:
            return waited
        goal = o.stage == dc.KO_WORDS["implementation"] and o.grade in ("③", "④")
        why = dc.prior_problem(o) if goal else None
        if why and "the chain loops" in why:
            raise Unknown("the inherits chain loops", self.path)
        with quiet_children():
            failures, checked = dc.check_order(self.path, self.home)
        if why:  # the goal review's state is the next step below, not a line to fix
            failures = [f for f in failures if f != f"order: {why}" and not (checked.held and f == checked.held[-1])]
        if failures:
            return answer(f"main: fix the order; `{command('dispatch', 'order', '--dry-run', self.path)}` lists the "
                          f"lines", f"{len(failures)} line(s) of the order check fail")
        if goal:
            found = self.goal_step(why)
            if found:
                return found
        note = "no other order is named in the prior line" if o.grade in ("③", "④") and not named else None
        return answer(f"next: {command('dispatch', 'order', self.path)}", "no seal and the order check passes", note)

    def goal_step(self, why):
        keys = self.goal_keys() or [self.name + "-goal"]
        for key in keys:
            found = self.waiting(self.key_lanes(key), self.last(key)[1], key)
            if found:
                return found
        for key in keys:
            row, _ = self.last(key)
            if row is not None and row[2] == 0:
                continue
            unit = key[:-len("-goal")] if key.endswith("-goal") else key
            plan = command("dispatch", "plan", self.area, unit, "--role", "goal")
            if row is not None and why is None:  # grade ③ with a main note: the gate takes it, or another round
                return answer(f"main: another goal review (`{plan}`) or the seal (`"
                              f"{command('dispatch', 'order', self.path)}`)",
                              f"goal round {row[1]} has H {row[2]} and main-{unit}.md is there")
            return self.cap_refusal(key) or answer(
                f"next: {plan}", f"goal round {row[1]} has H {row[2]}" if row else "no goal review is recorded")
        if why:
            return answer(f"main: the gate refuses the goal verdict of the prior line; "
                          f"`{command('dispatch', 'order', '--dry-run', self.path)}` says why",
                          "the prior line's verdicts are recorded with H 0")
        return None

    def sealed(self):
        """The next step of a sealed order that is not closed."""
        o = self.o
        made = dc.baseline(self.seal)[0].get("made_ns", 0)
        first_made = self.seal["entries"][0].get("made_ns", 0) // 10 ** 9
        ret = self.area / f"{self.name}{dc.RETURN_SUFFIX}"
        ret_ns = ret.stat().st_mtime_ns if ret.is_file() else None
        lanes = self.order_lanes()
        if ret_ns is None or ret_ns <= made:
            since = 0 if ret_ns is None else made // 10 ** 9
            found = self.waiting(lanes, since)
            if found:
                return found
            why = "no return and no lane sent" if ret_ns is None else (
                f"sealed again at {when(made // 10 ** 9)}, after the return: the lane writes it again")
            return answer(f"next: {ha.ORDER_FIELD}: {self.path}", why)

        tips = []
        for name in self.branches(o):
            if dc.branch_tip(o.top, name):
                stamp = dc.git_out(o.top, "log", "-1", "--no-show-signature", "--format=%ct", f"refs/heads/{name}")
                if stamp and int(stamp) >= first_made:
                    tips.append(int(stamp))
        tip = max(tips, default=0)
        newest = max(ret_ns // 10 ** 9, tip)

        need = []  # (key, role) of the verdicts the closing rows ask for
        for m in filter(None, map(dc.ROW.match, o.rows)):
            path = re.match(r"`([^`]+)`", m.group(3).strip()) if m.group(2) == "verdict" else None
            if path:
                key = rr.key_of(dc.under_top(o, path.group(1)))
                need.append((key, next(role for ending, role in ROLE_OF if key.endswith(ending))))
        need.sort(key=lambda n: n[1] != "review")
        rows_at = max((self.last(k)[1] for k, _ in need), default=0)
        found = self.working(lanes, max(rows_at, made // 10 ** 9))
        if found:
            return found
        asked = None
        for key, role in need:
            row, at = self.last(key)
            found = (self.judge_answer(key) if role == "judge" else None) or self.waiting(self.key_lanes(key), at, key)
            if not found and self.reservation(key):
                found = answer(f"wait: round {self.reservation(key)[0]} of {key}", "the gate reserved it",
                               self.lapse_note(key))
            if found:
                asked = asked or found
            elif row is None and not asked:  # a lane of an earlier key is still out: it is waited for first
                note = None
                if role == "judge" and dc.plan_second(o.top, self.home) == dc.load_sibling(
                        "rules_layer").SECOND_JUDGMENT_OUTSIDE:
                    note = "the second judgment runs on the outside review tool (cross_verify_run.py), not as a lane"
                return answer(f"next: {command('dispatch', 'plan', self.area, self.name, '--role', role)}",
                              f"no {role} verdict is recorded", note)
        if asked:
            return asked
        if need:
            found = self.settle(need, newest, lanes)
            if found:
                return found
        return self.closing(need, ret_ns, tip, made)

    def settle(self, need, newest, lanes):
        """The fix pass, the next round or the sorting that H left, or None when no H is left."""
        rev, rev_at = self.last(need[0][0])
        jud, jud_at = self.last(need[1][0]) if len(need) > 1 else (None, 0)
        # commits and returns are compared with the verdict's own time; a running lane with the record time
        rev_seen, jud_seen = self.judged(rev), self.judged(jud) if jud else 0
        if rev[2] > 0 and newest <= rev_seen:
            found = self.waiting(lanes, rev_at)
            if found:
                return found
            step = rr.next_step(rev[2], rev[1], self.cap)[len("next: "):]
            if rev[1] > self.cap:
                return self.cap_refusal(rev[0]) or answer(
                    f"next: fix pass, then review round {rev[1] + 1}", "an exemption is recorded", NOT_SEEN)
            return answer(f"next: {step}", f"review round {rev[1]} has H {rev[2]} and nothing changed since "
                          f"{when(rev_seen)}", NOT_SEEN)
        if jud is not None and jud[2] > 0 and newest <= jud_seen:
            return self.waiting(lanes, jud_at) or answer(
                "main: fix pass, close --triage, split, or record the debt and abandon",
                f"the second judgment has H {jud[2]} and nothing changed since {when(jud_seen)}", NOT_SEEN)
        if rev[2] > 0 or (jud is not None and jud[2] > 0 and rev_seen < newest):
            return self.cap_refusal(rev[0]) or answer(
                f"next: {command('dispatch', 'plan', self.area, self.name, '--role', 'review')}",
                f"a commit or a return after round {rev[1]}; round {rev[1] + 1} of {self.cap}")
        if jud is not None and jud[2] > 0:
            return answer("main: close --triage, or close --abandon and a merge by hand",
                          f"the second judgment has H {jud[2]} and the confirming review says H 0")
        return None

    def closing(self, need, ret_ns, tip, made):
        o = self.o
        for branch, count in dc.live_rows(o):
            if branch and count and not dc.live_check(o, branch, count, dc.branch_tip(o.top, branch))[0]:
                return answer(f"next: {command('dispatch', 'live', 'record', self.path)} <result file>",
                              f"no green live result for the tip of {branch}")
        rows_at = max((self.last(k)[1] for k, _ in need), default=0)
        fail = dc.last_close_fail(self.seals, self.name)
        note = None
        if need and tip > rows_at:
            note = f"a commit at {when(tip)} after the last verdict"
        if fail and fail // 10 ** 9 > max(ret_ns // 10 ** 9, tip, made // 10 ** 9, rows_at):
            return answer(f"main: the last close failed; `{command('dispatch', 'close', '--dry-run', self.path)}` says "
                          f"why", f"nothing changed since {when(fail // 10 ** 9)}", note)
        return answer(f"next: {command('dispatch', 'close', self.path)}", "every verdict it needs is recorded", note)

    def step(self):
        marker = self.marker
        if marker is not None and marker.get("abandoned"):
            if not self.has_row():
                return answer(f"next: {command('records', 'add', self.o.top, self.area.name, self.name, 'Superseded')}"
                              f" '<summary>'", "abandoned with no registry row")
            return answer("done", "abandoned and in the registry")
        pending = self.unrecorded()
        if pending:
            key, path = pending
            if key.endswith(rr.STRUCTURE_ENDING):
                return answer(f"main: record {path.name} from its saved return (review record --from-file)",
                              "a structure verdict is in the area and not in the ledger")
            return answer(f"next: {command('review', 'record', self.o.top, path)}",
                          f"{key} has a verdict file that is not in the ledger")
        if marker is not None and "undone" not in marker:
            if not self.has_row():
                return answer(f"next: {command('records', 'add', self.o.top, self.area.name, self.name, 'Completed')}"
                              f" '<summary>'", "closed with no registry row")
            left = self.unmerged(self.o) if self.branches(self.o) else []
            if left:
                return answer(f"main: merge or hold {', '.join(left)}; `{command('dispatch', 'merge', self.path)}` is "
                              f"one way", f"closed and its branch is not in {self.into}")
            return answer("done", "closed, in the registry and merged")
        found = self.gate()
        if found:
            return found
        return self.draft() if self.seal is None else self.sealed()


def next_of(path, home):
    """(first line, why, notes) for the order at `path`. A record that cannot be read is `cannot tell`."""
    try:
        return Unit(path, home).step()
    except Unknown as exc:
        return answer(f"cannot tell: {exc.why}; look at {exc.look}")
    except (dc.Stop, rr.Stop):
        raise
    except Exception as exc:  # a record read in a way no rule names: never a guessed step
        return answer(f"cannot tell: {type(exc).__name__} while reading the records; look at {path}")


def drafts_with_records(folder, home):
    """The orders of `folder` with no seal and no closed marker that the round ledger or the lane record names. The
    two records are read once: an area holds hundreds of old orders."""
    try:
        top, state = rr.state_location(folder, home)
        rows = rr.read_rows(state / rr.LEDGER_NAME, top)
        lanes = rr.read_text(state / ha.LANES_NAME, top) or ""
    except rr.Stop:
        return []  # every line of the open orders says so
    named = {r[0] for r in rows}
    for line in lanes.split("\n"):
        for kind, _, value in (c.partition("=") for c in line.split("\t")[2:]):
            if Path(value).parent == folder:
                named.add(Path(value).name[:-len(dc.ORDER_SUFFIX)] if kind == "order" else rr.key_of(value))
    seals = state / dc.SEAL_PARTS[-1]
    out = []
    for path in sorted(folder.glob(f"*{dc.ORDER_SUFFIX}")):
        name = path.name[:-len(dc.ORDER_SUFFIX)]
        keys = {name + ending for ending in ("", "-goal", "-judge", rr.STRUCTURE_ENDING)}
        if keys & named and not (seals / f"{name}.json").exists() and not (seals / f"{name}.closed").exists():
            out.append(name)
    return out


def over_in_registry(folder):
    """The names whose last registry row says Completed or Superseded."""
    try:
        text = (folder / dc.REGISTRY).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    status = {}
    for line in text.splitlines():
        cells = line.strip().strip("|").split("|") if line.startswith("|") else []
        if len(cells) > 1:
            status[dc.report_name(cells[0])] = cells[1].strip()
    return {name for name, state in status.items() if state.startswith(("Completed", "Superseded"))}


def area_lines(folder, home):
    """The lines for an area folder: the open orders of `dispatch audit`, the drafts with records, the stale names."""
    code, audit = dc.audit(folder, home)
    if code == dc.EXIT_USAGE:
        return None
    names = [m.group(1) for m in (re.match(r"audit: open order (\S+) \(", ln) for ln in audit) if m]
    drafts = [n for n in drafts_with_records(folder, home) if n not in names]
    lines, old = [], []
    over = over_in_registry(folder)
    for name in sorted(names + drafts):
        path = folder / f"{name}{dc.ORDER_SUFFIX}"
        if time.time() - path.stat().st_mtime <= STALE_DAYS * 86400:
            lines.append(f"{name}: {next_of(path, home)[0]}")
        elif name in names or name not in over:  # a sealed order stays until it is closed, whatever its row says
            old.append(name)
    if old:
        lines.append(f"unchanged for {STALE_DAYS} days or more: {', '.join(old)}")
    if not lines:
        lines.append("no open order")
    return lines + ["A lane sent without an order file is not listed here; `lanes table` shows it."]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(f"next_step: {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def main(argv=None) -> int:
    parser = Parser(prog="next_step.py", description="the one next step of an order, or of the open orders of an area")
    parser.add_argument("target", help="an order file (`<name>-order.md`) or an area folder")
    parser.add_argument("--home", type=Path, help="the home folder (default: yours)")
    args = parser.parse_args(argv)
    target = Path(args.target).resolve()
    try:
        if target.is_dir():
            lines = area_lines(target, args.home)
            if lines is None:
                print(f"next_step: {target} is not an area folder under records_root", file=sys.stderr)
                return EXIT_USAGE
        elif target.is_file() and target.name.endswith(dc.ORDER_SUFFIX):
            first, why, notes = next_of(target, args.home)
            lines = [first] + ([f"why: {why}"] if why else []) + ([f"note: {'; '.join(notes)}"] if notes else [])
        else:
            print(f"next_step: {target} is neither an order file nor an area folder", file=sys.stderr)
            return EXIT_USAGE
    except (dc.Stop, rr.Stop) as exc:
        print(f"next_step: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    print("\n".join(dc.one_line(line) for line in lines))
    return EXIT_OK


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_log = load("usage_log")
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("next_step.py", main) if usage_log else main())
