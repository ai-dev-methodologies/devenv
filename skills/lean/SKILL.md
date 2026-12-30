---
name: lean
description: Lean mode, on by default, keeps the main context small: short reports, short returns from delegated work, hooks that refuse large reads and outputs. With no argument it turns lean mode on for this project; `session` limits it to this session, `status` reports. Use when the user asks for lean mode.
argument-hint: "[on | session | status]"
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/devenv_state.py *)
---

# Lean Mode

Lean mode keeps the main session's context small: short reports, short returns from delegated work,
and hooks that stop large outputs before they land in the conversation. It is on by default in every
project, inside a git repository or not. The user turns it off for one project by typing
`/devenv:lean-off`, which records the off in the state file; this skill turns it back on for the project,
or for this session only. It stays as it is across `/devenv:handoff`, `/devenv:resume-handoff` and
compaction.

## Turning it on and reading its state

With no argument, this skill turns lean mode on for this project. Run the command for the argument:

| Argument | Effect | Command |
|---|---|---|
| nothing, or `on` | turns lean mode on for this project: removes the user's recorded off (back to the default), or records on when there is none | `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/devenv_state.py lean on --cwd ${CLAUDE_PROJECT_DIR} --py ${user_config.python}` |
| `session` or `on session` | turns lean mode on for this session only, in a project the user turned off; where it is already on, nothing is written and the script says so | `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/devenv_state.py lean on --cwd ${CLAUDE_PROJECT_DIR} --session ${CLAUDE_SESSION_ID} --py ${user_config.python}` |
| `status` | reports the state and turns nothing on | `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/devenv_state.py lean status --cwd ${CLAUDE_PROJECT_DIR} --session ${CLAUDE_SESSION_ID} --py ${user_config.python}` |
| `off`, or any argument that asks to turn it off | answers with one line, "To turn lean mode off, type `/devenv:lean-off` yourself.", and changes nothing | none |

- The project setting covers this project folder and every folder inside it, in every session. Its key
  is the git project of `${CLAUDE_PROJECT_DIR}`: the main worktree of a linked worktree, else the git
  toplevel, else the folder itself.
- The session setting covers this session only; other sessions in the project keep their own state.
- Any other argument: answer with the four usages in one line (`/devenv:lean`, `/devenv:lean session`,
  `/devenv:lean status`, `/devenv:lean-off`) and run nothing.
- The script prints one JSON line (`on`, `since`, `scope`, and `note` when it wrote nothing). Scope
  `default` means no entry: lean mode is on by default. Exit 3 means the state file is unreadable:
  report the `error` value as printed and change nothing.
- After turning it on, answer in one line with the scope the script printed and the project folder
  `${CLAUDE_PROJECT_DIR}`, for example `lean on (project: /work/app)`, and say once that the user turns
  it off by typing `/devenv:lean-off`. When the line has a `note`, answer with that note. For `status`,
  answer in one line with the printed state.
- The script is the only writer of the state file. Never write the state file with the Write or Edit
  tool, or change it with a shell command.

Turning lean off is the user's own step: the user types `/devenv:lean-off` themselves. This skill
never turns it off.

## While lean mode is on

These rules come before any other report format rule. Their priority order is: keep going, then find
problems by idempotent repetition, then save context.

**What the user must be told is never capped.** Lean's report line caps do not apply to items that
need the user's input, to the answer to what the user asked, or to the progress table the user's own
rules require in every report. Lean never summarizes or drops them. When two sentences of these rules
conflict, this exception wins.

**The main thread does not read sources to build them.** A full table, a full plan report and the answer
to a question keep their full length, but the main thread does not read source files, handoff files or
return cards to make them. When the user asks for a full table or a full plan report, have a subagent
that can write files (rule 2) build the table and print the table it returns as it is. A table over 30
lines, or one the gate sent back for its length, comes back as a file plus its first lines and the file's
path: print what came back and the path.
When the table lacks an item, ask the same agent for that item only (rule 2).

1. **Short reports.** A progress report is at most 5 lines: one line per lane whose state changed, in
   the form `lane · result · next · expected completion`. Give the full table of remaining work when
   the user asks, when a batch ends, or when the user's own rules require it in every report. A turn
   in which the user asks about progress, status or remaining work counts as asking for the table:
   answer it with the full table of remaining work. Read times from the system clock (for example
   `date +%H:%M`); never estimate them. When there is no measured duration to base an expected
   completion on, write `expected completion: unknown (no measured duration yet)`; never invent an
   estimate.
   When the report rules that apply to the user allow a report to leave out a remaining-work table
   that has not changed, run `lanes table --if-changed` and paste its output as it is: the full
   table when a row changed or no earlier report holds the table, else its notice lines and one end
   line `<footer> · unchanged since HH:MM · rows N · ledger <hash>`. Without such a rule, paste the
   full `lanes table` output.
   - Answer the user's questions short but complete, conclusion first. A table in the answer is
     built by a subagent, as above. The 5-line cap applies to progress reports and notification replies.
   - Two hook notes mark such turns for you. When the user's message holds a full-answer keyword
     (English and Korean ones by default, more in `## lean-full-keywords` of the user rules file; the
     list is in the plugin's docs/reference.md), a note asks for the full table of remaining work, built by a subagent
     and printed as it returns. When the message is a question (it ends with a question mark, or it
     holds a word for progress, status or remaining work), a note asks for a short, complete answer and,
     when the answer needs the full table, the table a subagent built. Both notes are word matches and
     can misfire; when a note is present, follow it.
2. **Delegated work returns its core only.** Ask every agent for a return of 30 lines or fewer with
   verdict, result and next action. Ask for the full text as a file path only from an agent that can
   write one: its definition's `tools` list holds Write, Edit or Bash, or the definition has no `tools`
   list (every tool). An agent whose `tools` list names read tools only returns its core and writes no
   file. The return also stays within 2,500 characters, and each of its result lines ends with how it
   was checked: `(ran)`, `(reran)`, `(read)`, `(inferred)` or `(unverified)`. Do not lower that limit in
   an order: the agent would drop text before anything is saved. When a saved return has to be shorter, the
   gate sends it back itself, and its request names the limit. Do not ask for copies of
   the return by message. Judge from the return. The return gate saves every return in full, so never
   write a review verdict out again with Write: record it with the engine's `review record` command,
   `review record <dir> <verdict file> --from-file <saved return> --line2 "<second line>"`
   (`review_rounds.py record`), where `<second line>` is the second line of the return you received. The
   saved return is the file a send-back names (the short return's `full text:` line), else the
   `~/.claude/state/returns/<session id>/<agent id>-<n>.md` whose first two lines are the first two lines
   of the return you received; an agent woken again saves its short answers too, so the highest number
   is not always the verdict. The reply saved right after a send-back for length is named `<agent id>-<n>-rewrite.md`;
   `review record` refuses it, so pick the agent's earlier `<agent id>-<n>.md` or record without `--from-file`. When a fact needed
   for the verdict is missing or unclear, do not read the full file: ask the same agent for that item
   only, or extract only the needed part with a script. Ask as many times as needed, narrowing each
   time (item, then evidence line, then the source range).
   One exception to the Write rule: when a lane's write of its verdict file is refused, write the text it returns
   between `--- verdict ---` and `--- end ---` to the verdict file as it came, without a change, and record that
   file with `review record <dir> <verdict file>` and no `--from-file`.
   Handle a returned lane with one command, `lanes settle <lane>`, and `--verdict <verdict file>` when it returned a
   verdict (with the same `--from-file` and `--line2` as above for a saved return): it records the verdict as
   `review record` does, marks the lane done and names the waiting rows that waited on it, in at most six lines. Run
   the same command again after a failure; it writes nothing twice. Then dispatch, defer or drop the rows it names.
   Without `--verdict` it records the verdict file the lane's prompt names when that file is there, and for either lane
   of a loop (`pair start`) every round of the loop, in order, with both lanes marked.
   When the call names an order file, keep its prompt within 800 characters: the file lines, the lines the agent
   type asks for, and what the order does not say.
   An agent whose definition has the pointer rule (the implementers) writes the whole return to the file the
   order names and returns a pointer of at most 8 lines and 1,200 characters with a `return file: <path>`
   line; the gate checks that the path is a non-empty regular file. Read only the lines of that file you need.
   To read a lane's return, run `lanes return <agent id or row name>`: it prints the text of the
   lane's last round as it is, a pointer included, within 30 lines and 2,500 characters and names
   the command for the rest; it exits 5 while the lane has not returned or was woken again, and 8
   when the lane returned but its text cannot be read whole.
3. **No large output.** Run long jobs so that only a summary line comes back. Read only the line range
   you need. Call tools with large output (an agent listing, for example) only when the verdict needs
   them.
4. **Keep going.** After handling a return, dispatch the next work in the same turn. Resume an
   interrupted agent with the same order. Ask the user only about what really blocks progress
   (a blocking finding, security, a push, a done condition, plan approval), all in one batch, and
   keep unblocked lanes running while waiting. A context-usage warning is not a reason to stop. When
   the session has to stop, write a handoff with `/devenv:handoff`; the next session finds lean mode
   still on.
5. **Idempotent repetition.** Running the same input again gives the same result. A rerun never
   overwrites results already made. Reviews block only on what the rules layer says blocks
   (`review-rounds`); record every problem found as one line so the next round handles it.
6. **Records go to files.** Decisions, history and long tables go to files; the conversation holds
   their paths.

Code, commands, paths, error messages, numbers and negations are never shortened or reworded.

Besides what the user must be told, only two things are exempt from the short report cap: security
warnings and the confirmation block before an irreversible action. Write both in full sentences. The 30-line return gate for subagents has
no exceptions. Its character limit has none either: no agent type is exempt, and the send-back names the limit
that holds.

## What the hooks enforce

While lean mode is on for the project or session, the plugin hooks enforce part of the rules above.
Lean mode is on unless the user recorded an off for the project; a state file that cannot be read is
judged as on, and the hooks say so in a notice. The Read and Bash hooks act on the main thread only, so
subagents can still read what their task needs.

- A Read of a large text file (over 32 KiB or 400 lines by default) is refused unless it asks for a
  line range within the limit: at most 400 lines and at most 32 KiB of the lines it selects. The
  refusal names offset, limit and delegation as the ways forward. Binary files and
  `~/.claude/handoffs/` are not refused.
- A report turn: when the user's message asks for a full table or a full report (a report phrase such
  as `full table` or `full report`; the list is in the plugin's docs/reference.md), the main thread's Reads are refused
  until the turn ends, except the ranges and rules files of the `/devenv:resume-handoff` read plan.
  When the turn started or woke a subagent, the restriction lasts until the turn that receives that
  subagent's return notice ends; it lapses after at most 60 minutes. The refusal says to delegate the
  table to a subagent. Without a usable read plan, a handoff file is still readable.
- A handoff is read by its read plan: `/devenv:resume-handoff` reads each `read plan:` range once,
  in order.
- Bash output over the limit is replaced (over 16 KiB or 200 lines by default): the conversation gets
  the first 40 lines and the path of a file holding the full output, to read with offset and limit.
- A text a subagent wrote (a saved return, a `-verdict` file, a `.md` or `.txt` it wrote in the last 14
  days; never a file git tracks) comes as a digest when it is opened whole, with Read or `cat <file>`,
  and is over 30 lines or 2,500 characters. `line 17: …` in it is line 17 of the file. Its lines are picked
  by how they start, not by what they say, and its last line names every line not shown: open what you
  need with a Read of up to 100 lines or 6,000 characters, or one line with the `sed` command it names. Do
  not open such a text part by part from its start. When the user asks for the text itself (`full text`, `verbatim`; the
  list is in the plugin's docs/reference.md), it comes whole until their next message or for 60 minutes, and the general
  limits of a Read and of Bash output still hold in that time.
  A shell command that opens such a text among other commands and prints over 4,000 characters keeps the
  start and the end of its stdout, and one line names the lines between and the saved full output (open
  them only when you need them); a command that runs `python` or `uv` comes as before.
- A subagent return longer than 30 lines is blocked and the subagent is asked to rewrite it shorter;
  so is one over its character limit (2,500 by default, less for some returns; the send-back names the
  limit that holds). Every return is first saved in full at
  `~/.claude/state/returns/<session id>/<agent id>-<n>.md` (removed after 14 days), and a send-back
  names that file and asks for a `full text: <path>` line in the shorter return. A return from a type
  whose definition asks for the check marks (the baseline definitions do) is sent back when it holds
  none of them; a review's return that holds only its first lines and the verdict file path needs
  none. One send-back per agent names every reason at once.
- A `TaskCreate` or `TaskUpdate` call whose subject is over 80 characters (a fixed limit) is refused, in
  subagents too. The refusal says how to send that call again (a shorter subject, the cut text at the end
  of the description); the hook moves no text, so whoever sends the call again moves it. A `TaskCreate` of
  the main thread is also refused while the task list holds 12 rows, finished ones included (`task_rows`):
  take rows off with TaskUpdate as the refusal says, then send the call again in a new message.
- At session start, a notice says lean mode is on and points back to these rules. While the project
  has no entry (on by default), the notice also names the limits and `/devenv:lean-off`, and the user
  sees it too, at every start.
- A full-answer keyword, a report phrase or a question in the user's message adds the note of rule 1
  for that turn.
- Writing the state file with Write or Edit, changing it with a shell command (a redirection, `rm`,
  `mv`, `cp`, or any copy, sync or unpack whose target is the state folder itself) and running the
  state tool's off command are refused, with lean mode on or off, in
  subagents too. The state tool's `lean on` passes.

The limits come from the rules layer: a `## lean-limits` section in `~/.claude/devenv.local.md` or
`<toplevel>/.claude/devenv.local.md` holds `key: number` lines (`read_bytes`, `read_lines`,
`bash_bytes`, `bash_lines`, `bash_head_lines`, `return_lines`, `return_chars`, `lane_file_lines`,
`lane_file_chars`, `lane_range_lines`, `lane_range_chars`). A value can raise a limit to at most 4
times its default; a larger value is cut to that cap with a warning.

What the hooks do not cover: tools whose output format is not documented (an agent listing, for
example), the length of the main session's own reports, and a file read through Bash in a report
turn. Those follow the rules above by convention only. A report phrase anywhere in a message starts a
report turn, also in a message that mainly hands over work ("carry on and give the full report at the
end"); a subagent started or woken in that turn keeps it, even one unrelated to the table, so the
main thread can Read only the read plan until the turn that receives the subagent's return notice
ends, or for up to 60 minutes. Delegate reads in such a turn. Measured once
(Claude Code 2.1.321, `claude -p`): a subagent's SendMessage to the main thread fires PreToolUse inside
the subagent and reaches the main thread as a UserPromptSubmit prompt (`<agent-message …>`), and a
background task's completion notice reaches it as a UserPromptSubmit prompt (`<task-notification>`);
no hook limits the length of either. Whether a hook fires for an idle notification's `result` was not
measured. The state file guard has the limits of the engine's other guarded places (docs/reference.md's
"Not refused" lines under "Evidence Guard"): a write to a relative name after changing into the folder
in a form the guard does not read for certain, a path with `..` or a glob in it, a path through a link outside
the forms docs/reference.md gives, a program that is on no list of writers (`ex`), code written out for an
interpreter, and a command one more shell builds at run time are not refused, and neither are an unpack
tool's bundled or long option forms (`-xC`, `--cd`, `-od`) or an unpack tool outside the guard's list. So an off is shown as well as guarded:
while lean mode is off for a project, every session start tells the user on screen. The hooks decide the project by the call's working folder, so a call
that changes folder out of the repository does not follow that project's off.
