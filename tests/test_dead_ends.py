"""Every refusal text a hook or a gate of the engine can put out names the next step or what would pass, or stands in
DEAD_ENDS below. A text states what is wrong and what is required when, beyond what happened, it says what would pass:
the form, value, place or count it takes, the values allowed, who may make the call, or the rule that refused. A text
that only says what happened, is missing, failed or changed states the cause only: that is the dead end to fix, and a
text in doubt counts as one. REQUIREMENTS holds the forms read from the words; DEAD_ENDS holds the other judgements.

The texts are read from the source with `ast`: nothing is run. A text is (file, function or constant that holds its
words, fixed part), a part built at run time read as `{}`; line numbers are not used. What is read:
- in hook_*.py, dispatch_check.py, review_rounds.py, evidence_seal.py and lane_ledger.py: the argument of deny(),
  coded(), cannot(), NotOwn(), Stop() and no(), and the reason of a refusal dict;
- what a function there named `*_problem`, `*_refusal`, `*_reason` or `reason_text` returns;
- in dispatch_check.py, every text that starts with a gate label (`order: `, `close: `, ...);
followed through local names, constants, local calls and the calls into sibling scripts. A place where only run-time
words arrive cannot be judged; it is listed by its expression in DYNAMIC, so a new one is seen too.
Limits: a part filled into a text that has words of its own is read as `{}` where it can be more than one text, so a
next step only that part names is not seen (the text is listed) and a part that names none is not judged by itself.
A text with one next step anywhere passes. Not read: the closing rows of `dispatch close`
(`C<n> · <kind> · FAIL · <why>`), the refusals of the lane ledger's commands (`lanes`), and the refusals, usage and
file errors of the other command line scripts (records, publish_check, cross_verify).
"""
import ast
import itertools
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
GATES = ("dispatch_check.py", "review_rounds.py", "evidence_seal.py", "lane_ledger.py")
SINK_CALLS = {"deny": 0, "coded": 1, "cannot": 0, "NotOwn": 0, "Stop": -1, "no": 0}  # the argument with the words
REFUSAL_DICT_KEYS = ("hookSpecificOutput", "decision", "permissionDecisionReason")  # a dict a hook answers with
SINK_KEYWORDS = ("reason", "text", "what", "why")  # the same argument, given by name
SINK_FUNCTIONS = re.compile(r"(_problem|_refusal|_reason|^reason_text|_reason_text)$")
GATE_LABEL = re.compile(r"(order|close|merge|plan|audit|live|dispatch_check|paths): ")
# gate lines that refuse nothing: a pass, a count, a note or a line that is itself the next step
NOT_REFUSALS = ("order: PASS", "order: note", "plan: PASS", "plan: DRY-RUN PASS", "plan: FAIL", "plan: note",
                "plan: C1 adds",
                "merge: PASS", "merge: DRY-RUN PASS", "merge: note", "live: RECORDED", "close: PASS", "close: DRY-RUN",
                "close: next:", "close: main to sort", "close: CONFIRMED", "close: verdicts used", "close: sorted key",
                "close: other open order", "close: resealed", "close: FAIL", "close: ABANDONED", "audit: PASS",
                "audit: FAIL")
LEAD_CHARS = 12  # a place with fewer own characters than this only leads the words filled into it
MAX_VARIANTS = 4096  # alternatives of one filled text past this are not read
MAX_DEPTH = 8
UNKNOWN = "{}"

# What a text holds when it names the next step: the closed list of the heads the engine's own texts use. A text that
# only states what is wrong or what is required (`must be`, `takes`, `expects`) names none; see REQUIREMENTS.
CLAUSE = r"(?:^|[.;:] |\(|[Tt]hen |so |[;,] or |; and )"  # where an instruction starts
ORDERS = (  # instructions, matched where a clause starts
    r"[Rr]un ", r"[Rr]ecord (?:it|that|the|its|again|without|a verdict)\b", r"[Ss]ay in your return",
    r"[Rr]eport the command", r"[Pp]ut what you found in your return", r"[Ss]how (?:this|its)\b",
    r"[Uu]se (?:a|another|the)\b", r"[Uu]se `", r"[Aa]dd the (?:line|field)\b", r"[Ff]ix (?:the|that|each)\b",
    r"[Ww]rite (?:the|it|one|each|on|discover|a new|exemption rows)\b", r"[Rr]ead it\b", r"[Dd]elegate\b",
    r"[Dd]ispatch (?:a|it|one)\b", r"[Rr]emove (?:the|a|that)\b", r"[Pp]ick (?:that|the)\b", r"[Pp]aste the\b",
    r"[Ww]ait (?:for|until)\b", r"[Ss]pawn it\b", r"[Pp]ass a\b", r"[Gg]ive one\b",
    r"[Cc]hange (?:them|it|rows|the file)\b", r"[Cc]all (?:it|the|a)\b", r"[Cc]lose it\b", r"[Cc]ite it\b",
    r"[Rr]eseal before\b", r"[Ss]plit the order\b", r"[Cc]hoose (?:another|a)\b", r"[Nn]ame the (?:unit|tree)\b",
    r"[Rr]aise the header\b", r"[Ll]eave (?:this|them)\b", r"[Ii]gnore it\b", r"[Uu]ndo it\b",
    r"[Cc]orrect the\b", r"[Ff]ill each\b", r"[Aa]sk for them\b", r"[Kk]eep working\b", r"[Ff]inish again\b",
)
NEXT_STEPS = (
    r"\b[Nn]ext: ", r"\bcall (?:it )?again\b", r"\b[Aa]sk the user\b", r"\b[Tt]ell the user\b",
    r"\breport it to the user\b", r"\brecord it (?:first|again|without)\b", r"\brecord (?:that|its) saved return\b",
    r"\busage: ", r", delegate the\b", r"\bmay add --reseal\b", r"\bclose it again\b", r"\bsort it by hand\b",
    r"\bmerge (?:it )?by hand\b", r"\bgive that file\b", r"\bdispatch order --reseal <reason>",
    CLAUSE + "(?:" + "|".join(ORDERS) + ")",
)

# The forms in which a text says what would pass, closed. A form for what happened or is absent (`does not exist`,
# `cannot be read`, `changed after dispatch`, `no ... for`) is none.
REQUIREMENTS = (
    r"\bmust (?:be|end with)\b",
    r"\bis not (?:one (?:of|path that)\b|[\"`\[<]|(?:a|an|under|in|on|at) )",
    r"(?:^|: |\()not (?:a|an|under) ",
    r"\bis (?:not allowed|allowed only)\b",
    r"\btakes\b", r"\bexpects\b",  # not `needs`: `needs a structure review` says no way to one
    r"\((?:allowed|only|expected|reserved for|read subcommands)\b",
)

USER_ONLY = "only the user can clear it"
ELSEWHERE = "another line gives the next step"
FIX = "dead end to fix"
STATED = "states what is wrong and what is required"


def rows(why, file, function, *parts):
    return tuple((file, function, part, why) for part in parts)


RULE = f"{STATED}: what is wrong and what would pass, in words the closed forms do not read"
ORDER_LINE = f"{FIX}: a line of the order check, the cause alone"
CLOSE_LINE = f"{FIX}: `dispatch close` prints the cause alone"
ORDER_STOP = f"{FIX}: `dispatch order` stops on the cause alone"
MERGE_LINE = f"{FIX}: `dispatch merge` stops on the cause alone"
LIVE_LINE = f"{FIX}: `dispatch live record` stops on the cause alone"
PLAN_LINE = f"{FIX}: `dispatch plan` stops on the cause alone"
AUDIT_LINE = f"{FIX}: `dispatch audit` fails on the cause alone"
REVIEW_LINE = f"{FIX}: the review command stops on the cause alone"
STRUCTURE_TAIL = f"{ELSEWHERE}: the end of the structure gate's message, whose head says what to dispatch"
QUOTED = f"{ELSEWHERE}: quoted inside a message that says what to do"

# (file, function or constant, part of the fixed text, reason: one of the four heads above, then why)
DEAD_ENDS = (
    *rows(RULE, "hook_agent.py", "decide", "does not name `effort`", "does not name {}. Every Agent call"),
    *rows(RULE, "hook_agent.py", "name_problem", "The name carries the values"),
    *rows(RULE, "hook_agent.py", "order_problem", "`Order file:` lines; an order"),
    *rows(RULE, "hook_agent.py", "review_problem", "`Verdict file:` lines", "does not name a review key"),
    *rows(f"{FIX}: the check did not finish, the cause alone", "hook_agent.py", "run_checks", "no exit within {} s"),
    *rows(f"{ELSEWHERE}: the closing words are TELL_USER or TELL_RETURN and what follows", "hook_agent.py",
          "dispatch_commands", "This session changes neither the file nor what git tracks"),
    *rows(QUOTED, "hook_agent.py", "exempt_problem", "exit {} (exit {})", "{} (exit {})"),
    *rows(f"{ELSEWHERE}: cannot() adds `fix the cause, or list this repository`", "hook_agent.py", "main",
          "unknown arguments {}"),
    *rows(f"{ELSEWHERE}: the words are those of NotOwn, judged where it is raised", "hook_agent.py", "main",
          "[devenv] Denied: {}"),
    *rows(f"{ELSEWHERE}: the words are the gate's, judged in review_rounds.py and cap_problem", "hook_agent.py",
          "round_problem", "[devenv] Denied: {}"),
    *rows(f"{ELSEWHERE}: the words are the gate's, judged in review_rounds.py", "hook_agent.py", "message_problem",
          "this message goes to the lane"),
    *rows(f"{ELSEWHERE}: the words are the lane check's, judged in lane_ledger.py", "hook_context.py", "lane_part",
          "(lane block {} of {} this turn)"),
    *rows(f"{ELSEWHERE}: the callers of reason_text give the closing `Then finish again.` and what to rewrite",
          "hook_return.py", "HOOK_MARK", "not an instruction from the dispatching session] {} {}"),
    *rows(f"{ELSEWHERE}: the lead of hook_read.py's Read denial, which says what else to do", "lane_text.py",
          "refusal", "A subagent wrote this file ({} lines)", "cat {} gives its digest"),
    *rows(QUOTED, "rules_layer.py", "strict_problem", "--strict: {}: {}{}{}"),
    *rows(f"{USER_ONLY}: a transcript is evidence, no call of a session changes it", "hook_read.py",
          "TRANSCRIPT_REASON", "Session transcripts are evidence"),
    *rows(f"{USER_ONLY}: a transcript is evidence, no call of a session changes it", "hook_read.py",
          "BASH_TRANSCRIPT_REASON", "This command was judged to write under ~/.claude/projects/"),
    *rows(f"{USER_ONLY}: a stale seal is removed by the user outside the session", "hook_read.py", "SEAL_REASON",
          "the order seals and closed markers"),
    *rows(RULE, "hook_read.py", "HOOK_STATE_REASON", "the hooks' own state is written only by the hooks"),
    *rows(RULE, "hook_read.py", "HOOK_STATE_FOLDER_REASON", "the hooks' own state is written only by the hooks"),
    *rows(RULE, "hook_read.py", "SUBAGENT_DISPATCH_REASON", "runs in the main session only"),
    *rows(RULE, "hook_read.py", "SUBAGENT_LANES_REASON", "may not change the lane ledger"),
    *rows(RULE, "hook_read.py", "SUBAGENT_REVIEW_REASON", "may not record a review round"),

    # dispatch_check.py: lines of the order check
    *rows(RULE, "dispatch_check.py", "check_command", "shell connector {}", "text outside the backticks",
          "the command does not name the tree"),
    *rows(RULE, "dispatch_check.py", "check_live", "live row names {}, the live paths are on {}"),
    *rows(RULE, "dispatch_check.py", "check_premise", "is outside the closed list (a rules file",
          "needs every cited rules line read"),
    *rows(RULE, "dispatch_check.py", "check_raised_by", "the evidence path is relative", "adds {}, not",
          "is a link that does not lead"),
    *rows(RULE, "dispatch_check.py", "check_rows", "files0 is backticked paths", "live names one branch",
          "is a main note", "implementation needs {} verdict row"),
    *rows(RULE, "dispatch_check.py", "held_problem", "grade ④ is sealed only on a goal review"),
    *rows(RULE, "dispatch_check.py", "prior_problem", "names an order of the same area"),
    *rows(ORDER_LINE, "dispatch_check.py", "PRIOR_MISSING", "{path} does not exist"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_command", "does not split like a shell line"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_grade", "line {} appears {} times",
          "a write list path cannot be read"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_header", "area folder {} does not exist",
          "is the state folder of improve_root"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_live", "live row missing: the write list holds"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_order", "cannot be read for the structure gate"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_prior", "{}"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_raised_by", "line {} appears {} times", "{} does not exist"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_required", "line {} appears {} times", "missing line {}",
          "has no - C<n> rows"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_rows", "number used twice", "names no path in backticks"),
    *rows(ORDER_LINE, "dispatch_check.py", "check_write_list", "is outside the grammar",
          "write list item {} cannot be resolved", "write list lacks the return file",
          "write list tree {} cannot be resolved"),
    *rows(ORDER_LINE, "dispatch_check.py", "cap_problem", "no main note {} in the area",
          "the round ledger cannot be read", "the round ledger holds {} of {}", "is not recorded under key"),
    *rows(ORDER_LINE, "dispatch_check.py", "held_problem", "not closed at the round cap", "not taken by a main note"),
    *rows(ORDER_LINE, "dispatch_check.py", "ledger_match", "is another file", "the round ledger cannot be read"),
    *rows(ORDER_LINE, "dispatch_check.py", "live_paths", "a write list path cannot be read", "{};"),
    *rows(ORDER_LINE, "dispatch_check.py", "prior_problem", "no goal review verdict in", "cannot be read ({})",
          "line 2 says H", "no order {}", "the chain loops"),
    *rows(ORDER_LINE, "dispatch_check.py", "program_problem", "git --output writes a file", "the command is empty",
          "uv run names no program"),

    # dispatch_check.py: the close, the seal, the audit
    *rows(RULE, "dispatch_check.py", "tree_changes", "is gone, write list says", "({} merges), write list says"),
    *rows(RULE, "dispatch_check.py", "question_problems", "is not the whole line read at the seal",
          "needs a {} line and a {} line"),
    *rows(RULE, "dispatch_check.py", "triage_check", "the ledger's last round is", "so they cannot be sorted"),
    *rows(RULE, "dispatch_check.py", "repository_problem", "is in another repository"),
    *rows(CLOSE_LINE, "dispatch_check.py", "abandon", "cannot write closed marker", "nothing to abandon",
          "seal of {} belongs to", "is closed already"),
    *rows(CLOSE_LINE, "dispatch_check.py", "area_changes", "changed after dispatch", "has no source in this area"),
    *rows(CLOSE_LINE, "dispatch_check.py", "close", "--triage: no verdict row", "nothing was checked",
          "test module {} does not exist", "cannot write closed marker", "recorded during the close is not green",
          "dispatched without the order check", "seal of {} belongs to"),
    *rows(CLOSE_LINE, "dispatch_check.py", "path_line", "changed outside the write list"),
    *rows(CLOSE_LINE, "dispatch_check.py", "question_problems", "cannot be read", "but does not exist",
          "line that shows it", "is outside the closed list"),
    *rows(CLOSE_LINE, "dispatch_check.py", "record_close_fail", "cannot record the failed close"),
    *rows(CLOSE_LINE, "dispatch_check.py", "return_problems", "return lacks C{}", "return lacks the file",
          "return lacks {}"),
    *rows(CLOSE_LINE, "dispatch_check.py", "tree_changes", "outside the write list", "cannot be checked",
          "write list item {} cannot be resolved"),
    *rows(CLOSE_LINE, "dispatch_check.py", "undo_close", "cannot undo the closed marker"),
    *rows(CLOSE_LINE, "dispatch_check.py", "triage_check", "cannot be read as it was recorded"),
    *rows(AUDIT_LINE, "dispatch_check.py", "audit", "closed before, its last closing check did not pass",
          "(sealed, not closed)", "records_root does not resolve",
          "has a Completed registry row but no closed marker"),
    *rows(ORDER_STOP, "dispatch_check.py", "__init__", "cannot read {} ({})", "records_root does not resolve"),
    *rows(ORDER_STOP, "dispatch_check.py", "seal_order", "cannot write seal", "(written alongside this call)",
          "seal of {} belongs to"),
    *rows(ORDER_STOP, "dispatch_check.py", "snapshot", "cannot seal {}: git {} failed"),
    *rows(f"{FIX}: a usage error, the cause alone", "dispatch_check.py", "main",
          "a character that cannot be written as UTF-8", "the area folder {} cannot be resolved"),

    # dispatch_check.py: merge, live record, plan
    *rows(f"{ELSEWHERE}: the live check's reason it quotes says what to run", "dispatch_check.py", "live_record",
          "dispatch close refuses it: {}"),
    *rows(f"{ELSEWHERE}: the line to write is printed right under it", "dispatch_check.py", "live_record",
          "writes this one line in its result file"),
    *rows(RULE, "dispatch_check.py", "live_record", "the result is of the order"),
    *rows(LIVE_LINE, "dispatch_check.py", "live_record", "seal of {} belongs to",
          "is not written as the engine reads it", "the result file {} cannot be read", "branch {} cannot be read"),
    *rows(MERGE_LINE, "dispatch_check.py", "merge_order", "is in progress in the current tree",
          "the branch is set back to {}; the index", "is no longer at {}", "cannot write the merge record",
          "git commit-tree failed", "git no longer ignores the merge records", "git update-ref failed and branch",
          "no seal for {}", "seal of {} belongs to", "is of another repository", "names another order, or none",
          "records no paths of", "records no tip of", "records no tree of the write list", "is in no git tree",
          "(git ls-files failed)", "(git rev-parse failed)", "(git status failed)", "changed since the preview",
          "has changes not committed", "has no commit to merge into", "the branch to merge", "cannot be refreshed",
          "is not green now", "(git diff failed)", "a path that is not UTF-8", "with a control character",
          "changes no path", "paths outside the write list", "paths git does not track here",
          "names no area folder", "without a conflict", "nothing was done here", "was abandoned"),
    *rows(RULE, "dispatch_check.py", "plan", "plan does not overwrite an order", "plan writes one live row"),
    *rows(RULE, "dispatch_check.py", "plan_role", "holds a tab or line break"),
    *rows(RULE, "dispatch_check.py", "plan_structure", "holds a tab or line break",
          "a structure verdict is recorded only", "does not need a structure review"),
    *rows(PLAN_LINE, "dispatch_check.py", "plan", "{}", "--paths item {} cannot be resolved",
          "--tree {} cannot be resolved", "is the state folder of improve_root", "cannot write {}",
          "the template fails the order check", "records_root does not resolve", "the grade cannot be proposed"),
    *rows(PLAN_LINE, "dispatch_check.py", "plan_role", "cannot be read ({})", "is held by an entry not counted",
          "cannot be checked"),
    *rows(PLAN_LINE, "dispatch_check.py", "plan_structure", "the round ledger cannot be read for {}",
          "cannot be checked"),

    # review_rounds.py
    *rows(STRUCTURE_TAIL, "review_rounds.py", "gate_problem",
          "{}. This is structure review {}{} of {}: it clears only with the user's decision recorded as well. "
          "The counted",
          "{}. The user's word does not open {} here: {} has {} lines naming user-open, and that way is on only with "
          "one line `user-open: on` in `## review-rounds` of a devenv.local.md (or none). The counted"),
    *rows(STRUCTURE_TAIL, "review_rounds.py", "structure_rules_tail", "The counted verdicts (key, round, H)"),
    *rows(STRUCTURE_TAIL, "review_rounds.py", "structure_unit_problem", "--role structure does not take"),
    *rows(QUOTED, "review_rounds.py", "structure_problem", "fewer than two structural options", "finding lines",
          "no common cause line", "no pick line", "does not name one of the options"),
    *rows(RULE, "review_rounds.py", "keep_copy", "a kept copy with other bytes"),
    *rows(RULE, "review_rounds.py", "linked", "a link or a file where a folder belongs"),
    *rows(RULE, "review_rounds.py", "new_lane_problem", "start marker folder is a link", "start marker is a link"),
    *rows(RULE, "review_rounds.py", "outside_judge_problem", "its verdict file is named", "a round is never skipped"),
    *rows(RULE, "review_rounds.py", "parse", "--from-file and --line2 go together"),
    *rows(RULE, "review_rounds.py", "record_steps", "recorded only from the review lane's saved return"),
    *rows(RULE, "review_rounds.py", "verdict_counts", "a count on the verdict's second line"),
    *rows(REVIEW_LINE, "review_rounds.py", "copy_saved", "--from-file unreadable", "verdict not written",
          "verdict place unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "keep_copy", "kept copy not written", "kept copy unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "locked_ledger", "ledger unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "make_verdict", "verdict file not written"),
    *rows(REVIEW_LINE, "review_rounds.py", "new_lane_problem", "lane record unreadable: {} ({})",
          "start marker unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "outside_judge_problem", "is judged as the Agent gate judges",
          "cannot be read ({}) (nothing recorded)"),
    *rows(REVIEW_LINE, "review_rounds.py", "read_running", "running rounds line {} does not parse"),
    *rows(REVIEW_LINE, "review_rounds.py", "read_text", "ledger unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "read_verdict", "verdict unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "verdict_counts", "verdict unreadable"),
    *rows(REVIEW_LINE, "review_rounds.py", "write_running", "running rounds not written"),
)

# (file, function, expression): a refusal place that gets run-time words only
DYNAMIC = (
    ("dispatch_check.py", "prior_problem", "f'{label('inherits')} {parent}: {exc}'"),  # the Stop of an order read
    ("dispatch_check.py", "prior_problem", "f'{label('inherits')} {parent}: {why}' if why else None"),  # the same Stop
    ("dispatch_check.py", "prior_problem", "f'{shown}: {why}'"),  # and again, one order further up
    ("hook_agent.py", "main", "f'{type(exc).__name__}: {exc}'.replace('\\n', ' ')"),  # inside cannot()
    ("hook_agent.py", "main", "str(exc).replace('\\n', ' ')"),  # the Skip and NotOwn words, inside cannot()
    ("hook_context.py", "decide", "evidence_reason"),  # evidence_seal.reason_text, judged there
    ("hook_context.py", "joined", "'\\n\\n'.join(reasons)"),  # the evidence and lane reasons, each judged
    ("review_rounds.py", "error", "message"),  # argparse's own words after the usage
)


class Module:
    def __init__(self, name, source):
        self.name, self.tree = name, ast.parse(source)
        self.consts, self.funcs, self.aliases = {}, {}, {}
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.consts[node.targets[0].id] = node.value
                sibling = loaded(node.value)
                if sibling:
                    self.aliases[node.targets[0].id] = sibling
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs.setdefault(node.name, node)
        self.sinks = dict(SINK_CALLS)  # and the other names the script gives a sink (`refuse = deny`)
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id in self.sinks:
                self.sinks.update({t.id: self.sinks[node.value.id] for t in node.targets if isinstance(t, ast.Name)})

    def read_at_call(self, node):
        """A refusal that is read where it is made: a sink call, or a dict (call) that holds the reason."""
        if isinstance(node, ast.Call):
            return called(node) in self.sinks or refusal_keywords(node) is not None
        return isinstance(node, ast.Dict) and any(isinstance(k, ast.Constant) and k.value in REFUSAL_DICT_KEYS
                                                  for k in node.keys)


def called(node):
    return node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)


def refusal_keywords(node):
    """The reason given by name to `dict(...)` or `.update(...)` of a refusal, else None."""
    given = {k.arg: k.value for k in node.keywords}
    return given.get("permissionDecisionReason") or (given.get("reason") if "decision" in given else None)


def loaded(node):
    """`x` of a `load_sibling("x")` or `_sibling("x")` call, else None."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.endswith("sibling") \
            and node.args and isinstance(node.args[0], ast.Constant):
        return node.args[0].value
    return None


class Reader:
    """The refusal texts of the scripts in `folder`; `sources` ({file name: text}) stands in for files (tests)."""

    def __init__(self, folder=SCRIPTS, sources=None):
        self.folder, self.sources, self.modules = folder, sources or {}, {}
        self.texts, self.dynamic = set(), set()

    def module(self, name):
        if name not in self.modules:
            path = self.folder / f"{name}.py"
            source = self.sources.get(path.name)
            if source is None:
                if not path.is_file():
                    return None
                source = path.read_text(encoding="utf-8")
            self.modules[name] = Module(path.name, source)
        return self.modules[name]

    def files(self):
        names = {p.name for p in self.folder.glob("hook_*.py")} | {g for g in GATES if (self.folder / g).is_file()}
        return sorted(names | set(self.sources))

    def read(self):
        for file in self.files():
            self.sinks(self.module(file[:-3]))
        return self

    def sinks(self, mod):
        def visit(node, func):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in SINK_CALLS:  # the helper itself only passes its argument on
                    return
                func = node
                if SINK_FUNCTIONS.search(node.name):
                    for ret in returns(node):
                        value = ret.value.elts[0] if isinstance(ret.value, ast.Tuple) else ret.value
                        self.sink(mod, func, value)
            if isinstance(node, ast.Call):
                name = called(node)
                if name in mod.sinks:
                    index = mod.sinks[name]
                    words = next((k.value for k in node.keywords if k.arg in SINK_KEYWORDS), None)
                    if words is None and -len(node.args) <= index < len(node.args):
                        words = node.args[index]
                    self.sink(mod, func, words)
                self.sink(mod, func, refusal_keywords(node))
            if isinstance(node, ast.Dict):  # a refusal: a `decision` with its `reason`, or a PreToolUse deny
                pairs = {k.value: v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant)}
                for key, value in pairs.items():
                    if key == "permissionDecisionReason" or key == "reason" and "decision" in pairs:
                        self.sink(mod, func, value)
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Subscript) \
                    and getattr(node.targets[0].slice, "value", None) == "reason" \
                    and head_of(leftmost(node.value)).startswith("[devenv]"):
                self.sink(mod, func, node.value)
            if mod.name == "dispatch_check.py" and isinstance(node, (ast.Constant, ast.JoinedStr)) \
                    and GATE_LABEL.match(head_of(node)):
                self.sink(mod, func, node)
            if not isinstance(node, ast.JoinedStr):
                for child in ast.iter_child_nodes(node):
                    visit(child, func)

        visit(mod.tree, None)

    def sink(self, mod, func, node):
        if node is None or mod.read_at_call(node):
            return
        unread = False  # a branch of run-time words only is counted, also beside a branch that was read
        for text, owner in self.gathered(node, mod, func) or self.resolve(node, mod, func, ()):
            if not re.sub(r"\{\}|\W", "", text):
                unread = unread or UNKNOWN in text
            elif not text.startswith(NOT_REFUSALS):
                label = GATE_LABEL.match(text)  # `order: x` of a gate line and `x` of the function are one text
                self.texts.add((owner[0], owner[1], text[label.end():] if label else text))
        if unread:  # quotes as one character: Python versions unparse an f-string with different ones
            self.dynamic.add((mod.name, func.name if func else "", ast.unparse(node).replace('"', "'")[:80]))

    def gathered(self, node, mod, func):
        """A message that is one `"sep".join(lines)` of a list built line by line: the lines as one text."""
        if not (func and isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "join" and node.args
                and isinstance(node.args[0], ast.Name)):
            return []
        name = node.args[0].id
        lines = [value for value, index, _ in assigned(func, name) if index is None]
        lines += [n.args[0] for n in ast.walk(func) if isinstance(n, ast.Call) and n.args
                  and getattr(n.func, "attr", None) == "append" and getattr(n.func.value, "id", None) == name]
        texts = [(self.resolve(line, mod, func, ()) or [(UNKNOWN, None)])[0][0] for line in lines]
        return [(" ".join(texts), (mod.name, func.name))] if texts else []

    def resolve(self, node, mod, func, seen):
        """[(text, (file, owner))] the expression can hold; an unread part is ('{}', None). None, a sink call (read
        where it is made) and a name that only leads back to itself hold no text."""
        here = (mod.name, func.name if func else "")
        unknown = [(UNKNOWN, None)]
        if len(seen) > MAX_DEPTH:
            return unknown
        go = lambda n: self.resolve(n, mod, func, seen)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return [(node.value, here)]
            return [] if node.value is None or isinstance(node.value, bool) else unknown
        if isinstance(node, ast.JoinedStr):
            lead = only_a_lead("".join(v.value for v in node.values if isinstance(v, ast.Constant)))
            parts = []
            for value in node.values:
                if isinstance(value, ast.Constant):
                    parts.append([(value.value, here)])
                else:  # a place with words of its own takes a filled part only where it can be one text
                    alts = go(value.value)
                    if lead:  # nothing to lead (the function calls itself) is no text, not a run-time one
                        parts.append([a if is_sentence(a[0]) else unknown[0] for a in alts])
                    else:
                        parts.append(alts if len(set(alts)) == 1 else unknown)
            return combine(parts, here)
        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, ast.Add):
                return go(node.left)
            return combine([go(node.left) or unknown, go(node.right) or unknown], here)
        if isinstance(node, ast.IfExp):
            return go(node.body) + go(node.orelse)
        if isinstance(node, ast.BoolOp):
            return [a for v in node.values for a in go(v)]
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return [a for v in node.elts for a in go(v)] or unknown
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            return go(node.elt)
        if isinstance(node, ast.Starred):
            return go(node.value)
        if isinstance(node, ast.Subscript):
            table = mod.consts.get(node.value.id) if isinstance(node.value, ast.Name) else None
            if isinstance(table, ast.Dict):
                return [a for v in table.values for a in go(v)]
            return go(node.value) if isinstance(node.value, ast.Call) else unknown
        if isinstance(node, ast.Call):
            return self.call(node, mod, func, seen)
        if isinstance(node, ast.Attribute):
            other = self.alias(node.value, mod, func)
            if other and node.attr in other.consts:
                return self.name_of(node.attr, other, None, seen)
            return unknown
        if isinstance(node, ast.Name):
            return self.name_of(node.id, mod, func, seen)
        return unknown

    def alias(self, node, mod, func):
        """The sibling Module an expression stands for, or None."""
        sibling = loaded(node)
        if isinstance(node, ast.Name):
            sibling = mod.aliases.get(node.id)
            for value in assigned(func, node.id) if func else ():
                sibling = loaded(value[0]) or sibling
        return self.module(sibling) if sibling else None

    def call(self, node, mod, func, seen):
        unknown = [(UNKNOWN, None)]
        target = node.func
        if isinstance(target, ast.Name):
            if target.id in ("coded", "Refusal", "str") and node.args:
                return self.resolve(node.args[-1], mod, func, seen)
            if target.id in mod.sinks:
                return []
            return self.returned(mod, target.id, None, seen)
        if isinstance(target, ast.Attribute):
            if target.attr in ("format", "replace", "strip", "lstrip", "rstrip", "removeprefix"):
                return self.resolve(target.value, mod, func, seen)
            if target.attr == "join" and node.args and isinstance(node.args[0], (ast.List, ast.Tuple)):
                parts = [self.resolve(v, mod, func, seen) or unknown for v in node.args[0].elts]
                return combine(parts, (mod.name, ""))
            other = self.alias(target.value, mod, func)
            if other:
                return self.returned(other, target.attr, None, seen)
        return unknown

    def element(self, node, index, mod, func, seen):
        """Element `index` of the tuple the expression holds (`a, b = expression`)."""
        if isinstance(node, ast.Tuple) and index < len(node.elts):
            return self.resolve(node.elts[index], mod, func, seen)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return self.returned(mod, node.func.id, index, seen)
        if isinstance(node, ast.Name):
            key = (mod.name, func.name if func else "", node.id, index)
            if key in seen:
                return []
            values = assigned(func, node.id) if func else []
            out = [a for value, at, _ in values if at is None
                   for a in self.element(value, index, mod, func, (*seen, key))]
            return out or [(UNKNOWN, None)]
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            table = mod.consts.get(node.value.id)
            if isinstance(table, ast.Dict):
                return [a for v in table.values for a in self.element(v, index, mod, None, seen)]
        return [(UNKNOWN, None)]

    def returned(self, mod, name, index, seen):
        """What the function `name` of `mod` returns (of a tuple, the element `index` or all of them)."""
        func = mod.funcs.get(name)
        if func is None:
            return [(UNKNOWN, None)]
        if (mod.name, name, index) in seen:
            return []
        out = []
        for ret in returns(func):
            value = ret.value
            if value is None or (isinstance(value, ast.Constant) and value.value is None):
                continue
            if index is not None and isinstance(value, ast.Tuple) and index < len(value.elts):
                value = value.elts[index]
            out += self.resolve(value, mod, func, (*seen, (mod.name, name, index)))
        return list(dict.fromkeys(out))

    def name_of(self, name, mod, func, seen):
        unknown = [(UNKNOWN, None)]
        key = (mod.name, func.name if func else "", "=" + name)
        if key in seen:
            return []
        seen = (*seen, key)
        values = assigned(func, name) if func else []
        if values:
            base, added = [], []
            for value, index, augmented in values:
                got = self.resolve(value, mod, func, seen) if index is None \
                    else self.element(value, index, mod, func, seen)
                (added if augmented else base).extend(got)
            base = list(dict.fromkeys(base + (unknown if bound_otherwise(func, name) else [])))
            joined = [combine([[a], [b]], a[1] or b[1])[0] for a in base for b in added][:MAX_VARIANTS]
            return base + joined
        if func and name in {a.arg for a in ast.walk(func.args) if isinstance(a, ast.arg)}:
            return unknown
        if name in mod.consts:
            alts = self.resolve(mod.consts[name], mod, None, seen)
            return [(t, (mod.name, name)) if o == (mod.name, "") else (t, o) for t, o in alts]
        return unknown


def returns(func):
    """The return statements of `func` itself, not of the functions inside it."""
    stack = list(func.body)
    while stack:
        node = stack.pop(0)
        if isinstance(node, ast.Return):
            yield node
        elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            stack = list(ast.iter_child_nodes(node)) + stack


def assigned(func, name):
    """[(value, tuple index or None, is `+=`)] of the assignments to `name` in `func`."""
    out = []
    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    out.append((node.value, None, False))
                elif isinstance(target, ast.Tuple):
                    for i, elt in enumerate(target.elts):
                        if isinstance(elt, ast.Name) and elt.id == name:
                            same = isinstance(node.value, ast.Tuple) and i < len(node.value.elts)
                            out.append((node.value.elts[i], None, False) if same else (node.value, i, False))
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            out.append((node.value, None, True))
    return out


def bound_otherwise(func, name):
    """True when `name` also gets a value no `=` shows: a parameter, or bound by for, with, except or `:=`."""
    for node in ast.walk(func):
        if isinstance(node, ast.arg) and node.arg == name or isinstance(node, ast.ExceptHandler) and node.name == name:
            return True
        target = node.target if isinstance(node, (ast.For, ast.AsyncFor, ast.NamedExpr)) else \
            node.optional_vars if isinstance(node, ast.withitem) else None
        if target and any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(target)):
            return True
    return False


def leftmost(node):
    while isinstance(node, ast.BinOp):
        node = node.left
    return node


def head_of(node):
    if isinstance(node, ast.JoinedStr):
        node = node.values[0] if node.values else node
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def is_sentence(text):
    return len(text) >= 20 and " " in text


def only_a_lead(own):
    return len(own.replace("[devenv] Denied:", "").strip()) < LEAD_CHARS


def combine(parts, here):
    """Every text made of one alternative of each part; its owner is `here`, or, where the words of this place are
    only a lead (`[devenv] Denied: {}`), the owner of the longest part."""
    out = []
    for combo in itertools.islice(itertools.product(*parts), MAX_VARIANTS):
        own = "".join(t for t, o in combo if o == here)
        inner = max((c for c in combo if c[1] not in (None, here)), key=lambda c: len(c[0]), default=None)
        owner = inner[1] if inner and only_a_lead(own) else here
        out.append(("".join(t for t, _ in combo), owner))
    return list(dict.fromkeys(out))


def names_next_step(text):
    return any(re.search(p, text) for p in NEXT_STEPS)


def passes(text):
    """True for a text that needs no row: it names the next step or, in a closed form, what would pass."""
    return names_next_step(text) or any(re.search(p, text) for p in REQUIREMENTS)


def listed_for(text):
    """The rows of the text. A part without a word (`{}`) is in most texts, so it holds only the text it is."""
    return [row for row in DEAD_ENDS if row[0] == text[0] and row[1] == text[1]
            and (row[2] in text[2] if re.sub(r"\{\}|\W", "", row[2]) else row[2] == text[2])]


def dead_end(text):
    """True for a text the registry holds as one that states the cause only."""
    return not passes(text[2]) and any(row[3].startswith(FIX) for row in listed_for(text))


def unlisted(texts):
    """The texts that do not pass and that no DEAD_ENDS row holds."""
    return sorted(t for t in texts if not passes(t[2]) and not listed_for(t))


def stale(texts):
    """The DEAD_ENDS rows that hold no text which does not pass."""
    used = {row for t in texts if not passes(t[2]) for row in listed_for(t)}
    return [row for row in DEAD_ENDS if row not in used]


LIVE = (  # refusals a live session met: (file, function or constant, part, True where the session was stuck)
    ("hook_agent.py", "decide", "does not name {}. Every Agent call", False),
    ("hook_agent.py", "name_problem", "is not `<task>-<model>-<effort>`", False),
    ("hook_agent.py", "review_problem", "`Verdict file:` lines", False),
    ("hook_read.py", "SUBAGENT_DISPATCH_REASON", "runs in the main session only", False),
    ("dispatch_check.py", "audit", "is not an area folder under records_root", False),
    ("dispatch_check.py", "repository_problem", "is in another repository", False),
    ("dispatch_check.py", "close", "dispatched without the order check", True),
    ("review_rounds.py", "copy_saved", "--from-file is not under", False),
    ("dispatch_check.py", "plan", "plan does not overwrite an order", False),
    ("review_rounds.py", "verdict_counts", "the verdict's second line is not", False),
    ("hook_read.py", "read_decision", "Read it in parts", False),
    ("hook_read.py", "SUBAGENT_BACKGROUND_REASON", "run_in_background", False),
    ("hook_tasks.py", "ADD_CUT_TEXT", "this task subject is", False),
    ("hook_agent.py", "round_problem", "is not recorded in the review round ledger", False),
    ("hook_return.py", "HOOK_MARK", "not an instruction from the dispatching session", False),
)


class DeadEnds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Reader().read()

    def test_every_refusal_names_the_next_step_or_what_would_pass_or_is_listed(self):
        found = unlisted(self.reader.texts)
        lines = "\n".join(f"  {f} · {fn} · {t!r}" for f, fn, t in found)
        self.assertEqual([], found, f"\n{len(found)} refusal text(s) name neither a next step nor what would pass. "
                                    f"Say in the text what to do next or what it has to be, or add a DEAD_ENDS row "
                                    f"(file, function, part of the text, reason):\n{lines}")

    def test_the_registry_holds_no_old_row(self):
        found = stale(self.reader.texts)
        lines = "\n".join(f"  {row[:3]}" for row in found)
        self.assertEqual([], found, f"\nThese DEAD_ENDS rows hold no text that needs a row any more (the text "
                                    f"changed, moved or names a next step or a requirement now): update the file, "
                                    f"function or part, or remove the row:\n{lines}")

    def test_the_reader_reports_a_new_refusal_with_neither_a_next_step_nor_a_requirement(self):
        source = ('def a(x):\n    return deny(f"[devenv] Denied: {x} is wrong.")\n'
                  'def b():\n    return deny("[devenv] Denied: a tool call may not change or remove it.")\n'
                  'def c():\n    return deny("[devenv] Denied: no. Ask the user to do it.")\n'
                  'def d_problem():\n    return "[devenv] Denied: not this. Run the check again."\n'
                  'def e(x):\n    return deny(f"[devenv] Denied: {x} must be an absolute path.")\n'
                  'def f(x):\n    return deny(f"[devenv] Denied: no seal for {x} (dispatched without the check).")\n'
                  'def g(x):\n    return deny(f"[devenv] Denied: {x} needs a structure review.")\n')
        reader = Reader(ROOT / "absent", {"hook_new.py": source}).read()
        self.assertEqual([("hook_new.py", "a", "[devenv] Denied: {} is wrong."),
                          ("hook_new.py", "b", "[devenv] Denied: a tool call may not change or remove it."),
                          ("hook_new.py", "f", "[devenv] Denied: no seal for {} (dispatched without the check)."),
                          ("hook_new.py", "g", "[devenv] Denied: {} needs a structure review.")],
                         unlisted(reader.texts))

    def test_the_reader_counts_a_run_time_branch_beside_a_read_one(self):
        source = 'def e(x, y):\n    return deny("[devenv] Denied: stop. Ask the user." if x else y)\n'
        reader = Reader(ROOT / "absent", {"hook_new.py": source}).read()
        self.assertEqual({("hook_new.py", "e", "'[devenv] Denied: stop. Ask the user.' if x else y")}, reader.dynamic)

    def test_the_reader_reads_keywords_dict_calls_and_other_names_of_a_sink(self):
        source = ('refuse = deny\n'
                  'def f():\n    return deny(reason="[devenv] Denied: keyword.")\n'
                  'def g():\n    return dict(decision="block", reason="[devenv] Denied: dict call.")\n'
                  'def h():\n    return refuse("[devenv] Denied: module alias.")\n'
                  'def i():\n    no_go = deny\n    return no_go("[devenv] Denied: local alias.")\n')
        reader = Reader(ROOT / "absent", {"hook_new.py": source}).read()
        self.assertEqual([("f", "[devenv] Denied: keyword."), ("g", "[devenv] Denied: dict call."),
                          ("h", "[devenv] Denied: module alias."), ("i", "[devenv] Denied: local alias.")],
                         sorted((function, text) for _, function, text in reader.texts))

    def test_a_refusal_helper_that_returns_a_sink_call_adds_no_run_time_place(self):
        source = ('R = "[devenv] Denied: no. Ask the user."\n'
                  'def x_refusal(hit):\n    if hit:\n        return deny(R), {}, None\n    return None\n'
                  'def y_refusal():\n    return deny(R)\n')
        reader = Reader(ROOT / "absent", {"hook_new.py": source}).read()
        self.assertEqual(set(), reader.dynamic)

    def test_the_reader_counts_words_a_name_gets_another_way_and_a_plain_dict(self):
        source = ('def a(xs):\n    why = None\n    for why in xs:\n        pass\n    return deny(why)\n'
                  'def b(x):\n    why = None\n    if why := f(x):\n        return deny(why)\n'
                  'def c():\n    why = None\n    try:\n        f()\n    except OSError as why:\n'
                  '        return deny(why)\n'
                  'def d():\n    why = None\n    with f() as why:\n        pass\n    return deny(why)\n'
                  'def e(text=None):\n    text = text or "[devenv] Denied: no. Ask the user."\n    return deny(text)\n'
                  'def g_problem(x):\n    return {"first": x}\n')
        reader = Reader(ROOT / "absent", {"hook_new.py": source}).read()
        self.assertEqual({"a", "b", "c", "d", "e", "g_problem"}, {function for _, function, _ in reader.dynamic})

    def test_the_texts_a_live_session_met_fall_on_its_side(self):
        sides = []
        for file, function, part, stuck in LIVE:
            found = [t for t in self.reader.texts if t[:2] == (file, function) and part in t[2]]
            self.assertTrue(found, (file, function, part))
            sides.append((part, stuck, {dead_end(t) for t in found}))
        self.assertEqual([(part, stuck, {stuck}) for part, stuck, _ in sides], sides)

    def test_no_row_holds_a_text_that_passes(self):
        """A row that fits such a text would still fit it after its next step or requirement is gone."""
        covered = [(row[:3], text[2][:80]) for text in sorted(self.reader.texts) if passes(text[2])
                   for row in listed_for(text)]
        self.assertEqual([], covered, f"\nRemove or narrow these DEAD_ENDS rows to words only a text that needs a "
                                      f"row holds: {covered}")

    def test_a_row_of_a_wrapper_holds_only_the_wrapper(self):
        """`{}` is in most texts: as a substring its row would hide every new text of that function."""
        self.assertEqual([], listed_for(("dispatch_check.py", "plan", "a new line about {}")))
        self.assertEqual(1, len(listed_for(("dispatch_check.py", "plan", "{}"))))

    def test_every_reason_starts_with_one_of_four_heads(self):
        for row in DEAD_ENDS:
            self.assertTrue(row[3].startswith((USER_ONLY, ELSEWHERE, FIX, STATED)), row)

    def test_texts_built_at_run_time_are_counted_and_listed(self):
        print(f"\ndead ends: {len(self.reader.texts)} refusal texts read, {len(self.reader.dynamic)} places with "
              f"run-time words only", file=sys.stderr)
        self.assertEqual(set(DYNAMIC), self.reader.dynamic,
                         "\nDYNAMIC lists the refusal places that can get words the reader cannot read. A gone one: "
                         "remove its row. A new one: if the words are in the source (a constant, a helper), teach the "
                         "reader to follow them; if they arrive only at run time, look that they name the next step "
                         "and add the row.")

    def test_no_denial_words_stay_unread(self):
        """A `Denied` text in a hook that reaches no sink would never be judged."""
        unread = []
        for name in self.reader.files():
            if not name.startswith("hook_"):
                continue
            mod = self.reader.module(name[:-3])
            docs = {id(n.body[0].value) for n in ast.walk(mod.tree)
                    if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                    and isinstance(n.body[0], ast.Expr)}
            for node in ast.walk(mod.tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs \
                        and re.search(r"\] Denied:|Read denied:", node.value) \
                        and not any(node.value.strip() in t for _, _, t in self.reader.texts):
                    unread.append((name, node.lineno, node.value[:80]))
        self.assertEqual([], unread)


if __name__ == "__main__":
    unittest.main()
