"""Tests for the two time limits on the judgement of a subagent call (scripts/hook_read.py, order closerun-cpu, C-45):
TIME_LIMIT seconds of processor time and WALL_LIMIT seconds on the clock. A judgement that a busy computer or a slow git
makes late is no longer refused; one that computes without end or waits without end still is (counter `guard` 17).

judged() runs in this process with a slowed or failing decide(), and once as the hook itself with a slow git. HOME is a
temporary folder. Clock time is only held from below, so a loaded computer fails nothing here.
"""
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
TIMERS = hasattr(signal, "setitimer") and hasattr(signal, "ITIMER_PROF")
OFF = (0.0, 0.0)
CPU_TEXT = "could not be judged (no decision within {} s of processor time)"
WALL_TEXT = "could not be judged (no decision within {} s)"


def load():
    spec = importlib.util.spec_from_file_location("hook_read_cputime", SCRIPTS / "hook_read.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LimitTests(unittest.TestCase):
    def test_the_two_limits(self):
        hook = load()
        self.assertEqual((5.0, 30.0), (hook.TIME_LIMIT, hook.WALL_LIMIT))


@unittest.skipUnless(TIMERS, "no interval timers here: no limit (Windows)")
class TimerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.proj = self.tmp / "root", self.tmp / "home", self.tmp / "proj"
        for folder in (self.root, self.home, self.proj):
            folder.mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        patch = mock.patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        patch.start()
        self.addCleanup(patch.stop)
        self.hook, self.real = load(), None
        self.real = self.hook.decide
        # The handlers judged() must put back. They also keep a stray SIGPROF from ending the test process.
        self.rang = []
        self.handlers = {num: (lambda signum, frame: self.rang.append(signum)) for num in (signal.SIGALRM, signal.SIGPROF)}
        for num, handler in self.handlers.items():
            self.addCleanup(signal.signal, num, signal.signal(num, handler))
        for clock in (signal.ITIMER_REAL, signal.ITIMER_PROF):  # runs before the handlers go back
            self.addCleanup(signal.setitimer, clock, 0)

    def data(self, command="ls", subagent=True):
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(self.proj),
                "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "tool_use_id": "toolu_1"}
        if subagent:
            data.update(agent_id="a0123456789abcdef", agent_type="general-purpose")
        return data

    def before(self, step):
        """decide() runs `step` first and then judges as it does."""
        def decide(data, root):
            step()
            return self.real(data, root)
        self.hook.decide = decide

    def judged(self, **kw):
        try:
            return self.hook.judged(self.data(**kw), str(self.root))
        except self.hook.OutOfTime:
            self.fail("OutOfTime left judged(): the hook would end with an error and the call would go ahead")

    def refused(self, text):
        out, counters, _ = self.judged()
        self.assertIsNotNone(out, "the call passed")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn(text, out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual({"guard": 17, "unknown": 0}, counters)

    def timers(self):
        return signal.getitimer(signal.ITIMER_REAL), signal.getitimer(signal.ITIMER_PROF)

    def as_before(self):
        self.assertEqual((OFF, OFF), self.timers())
        self.assertEqual(self.handlers, {num: signal.getsignal(num) for num in self.handlers})


class LateTests(TimerCase):
    """What runs out of which limit."""

    def test_a_judgement_that_is_only_late_passes(self):
        self.before(lambda: time.sleep(6))
        self.assertEqual((None, None, None), self.judged())

    def test_a_slow_git_does_not_refuse_a_call(self):
        """The hook as a script, with a git that takes 6 seconds the first time it is asked."""
        real, folder, asked = shutil.which("git"), self.tmp / "bin", self.tmp / "asked"
        folder.mkdir()
        slow = folder / "git"
        slow.write_text(f"#!/bin/sh\n[ -e '{asked}' ] || {{ : > '{asked}'; sleep 6; }}\nexec '{real}' \"$@\"\n",
                        encoding="utf-8")
        slow.chmod(0o755)
        env = dict(os.environ, PATH=f"{folder}{os.pathsep}{os.environ['PATH']}")
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                              input=json.dumps(self.data()), capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.proj), env=env, timeout=120)
        self.assertTrue(asked.exists(), "the hook asked git nothing")
        self.assertEqual((0, "", ""), (proc.returncode, proc.stdout, proc.stderr))

    def test_an_endless_computation_is_refused_by_processor_time(self):
        self.hook.TIME_LIMIT = 1.0

        def spin():
            while True:
                pass
        self.before(spin)
        started = time.process_time()
        self.refused(CPU_TEXT.format(1))
        self.assertGreater(time.process_time() - started, 0.8)
        self.as_before()

    def test_a_wait_past_the_clock_limit_is_refused(self):
        self.hook.WALL_LIMIT = 0.5
        self.before(lambda: time.sleep(10))
        started = time.monotonic()
        self.refused(WALL_TEXT.format("0.5"))
        self.assertGreater(time.monotonic() - started, 0.4)
        self.as_before()

    def test_out_of_time_without_words_names_processor_time(self):
        self.hook.decide = mock.Mock(side_effect=self.hook.OutOfTime())
        self.refused(CPU_TEXT.format(5))


class SignalTests(TimerCase):
    """OutOfTime is raised once and never leaves judged()."""

    def test_both_signals_at_once(self):
        both = {signal.SIGALRM, signal.SIGPROF}
        self.addCleanup(signal.pthread_sigmask, signal.SIG_UNBLOCK, both)

        def together():
            signal.pthread_sigmask(signal.SIG_BLOCK, both)
            for num in both:
                signal.raise_signal(num)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, both)
        self.before(together)
        self.refused("could not be judged (no decision within ")
        self.as_before()
        self.assertEqual([], self.rang)  # both came while judged() held them

    def test_a_signal_while_a_failed_judgement_is_named(self):
        for num in (signal.SIGALRM, signal.SIGPROF):
            sent = []

            class Named(type):
                @property
                def __name__(cls):  # read by judged() for the words of the refusal
                    sent.append(num)
                    signal.raise_signal(num)
                    return "Boom"

            class Failure(Exception, metaclass=Named):
                pass
            with self.subTest(signal=num.name):
                self.hook.decide = mock.Mock(side_effect=Failure())
                self.refused("could not be judged (Boom)")
                self.assertEqual([num], sent)
                self.as_before()


class PutBackTests(TimerCase):
    """After a judgement both timers are off and both handlers are the ones from before."""

    def seen(self, then=None):
        """decide() notes the timers and handlers it runs under."""
        found = []

        def step():
            found.append((self.timers(), {num: signal.getsignal(num) for num in self.handlers}))
            if then:
                then()
        self.before(step)
        return found

    def both_on(self, found):
        (((wall, _), (cpu, _)), handlers), = found
        self.assertTrue(0 < wall <= 30 and 0 < cpu <= 5.1, (wall, cpu))  # the kernel may round the second up
        for num, handler in self.handlers.items():
            self.assertIsNot(handler, handlers[num])

    def test_after_a_pass(self):
        found = self.seen()
        self.assertEqual((None, None, None), self.judged())
        self.both_on(found)
        self.as_before()

    def test_after_a_refusal(self):
        found = self.seen()
        out, counters, _ = self.judged(command="rm ~/.claude/projects/p/a.jsonl")
        self.assertEqual({"guard": 3, "unknown": 0}, counters)
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.both_on(found)
        self.as_before()

    def test_after_an_error(self):
        found = self.seen(lambda: 1 / 0)
        self.refused("could not be judged (ZeroDivisionError)")
        self.both_on(found)
        self.as_before()

    def test_after_a_handler_that_cannot_be_set(self):
        real = signal.signal
        for broken in (signal.SIGALRM, signal.SIGPROF):
            def refuse(num, handler):
                if num == broken and handler is not self.handlers[num]:
                    raise RuntimeError("no handler")
                return real(num, handler)
            with self.subTest(signal=broken.name), mock.patch.object(signal, "signal", refuse):
                self.refused("could not be judged (RuntimeError)")
            self.as_before()


class NoTimerTests(TimerCase):
    """Who is judged with no limit, or with the clock alone."""

    def note(self):
        found = []
        self.before(lambda: found.append((self.timers(), signal.getsignal(signal.SIGPROF))))
        return found

    def test_a_main_session_call_sets_no_timer(self):
        found = self.note()
        self.assertEqual((None, None, None), self.judged(subagent=False))
        self.assertEqual([((OFF, OFF), self.handlers[signal.SIGPROF])], found)
        self.as_before()

    def test_outside_the_main_thread_there_is_no_timer(self):
        found, got = self.note(), []
        thread = threading.Thread(target=lambda: got.append(self.judged()))
        thread.start()
        thread.join()
        self.assertEqual([(None, None, None)], got)
        self.assertEqual([((OFF, OFF), self.handlers[signal.SIGPROF])], found)

    def test_without_itimer_prof_the_clock_alone(self):
        found, prof = self.note(), signal.ITIMER_PROF
        self.timers = lambda: (signal.getitimer(signal.ITIMER_REAL), signal.getitimer(prof))
        self.addCleanup(setattr, signal, "ITIMER_PROF", prof)
        del signal.ITIMER_PROF
        self.assertEqual((None, None, None), self.judged())
        (((wall, _), cpu), handler), = found
        self.assertGreater(wall, 0)
        self.assertEqual((OFF, self.handlers[signal.SIGPROF]), (cpu, handler))
        self.as_before()
        self.hook.WALL_LIMIT = 0.5
        self.before(lambda: time.sleep(10))
        self.refused(WALL_TEXT.format("0.5"))
        self.as_before()

    def test_a_system_that_refuses_itimer_prof_has_the_clock_alone(self):
        real = signal.setitimer

        def refuse(clock, *rest):
            if clock == signal.ITIMER_PROF:
                raise signal.ItimerError(22, "Invalid argument")
            return real(clock, *rest)
        found = self.note()
        with mock.patch.object(signal, "setitimer", refuse):
            self.assertEqual((None, None, None), self.judged())
            self.assertGreater(found[0][0][0][0], 0)
            self.as_before()
            self.hook.WALL_LIMIT = 0.5
            self.before(lambda: time.sleep(10))
            self.refused(WALL_TEXT.format("0.5"))
            self.as_before()


if __name__ == "__main__":
    unittest.main()
