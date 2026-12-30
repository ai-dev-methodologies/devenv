# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are dates (`YYYY.MM.DD-N`), the
same value that every run writes to the run log as `version`.

## Unreleased

## [2026.12.30-1] - 2026-12-30

### Added

- `scripts/test_runner.py --again <earlier log>` runs only the files that run did not pass and those the changes since it reach, keeps the other passes and is refused with its reason when they cannot be kept (each run now writes `<log>.d/run.json` for it); and `run_detached.py start` for a run that still goes answers with the `wait` command, exit 0 for the same command and folder (C-45).
- `records add` follows a Completed or Superseded row of an order with a `next:` line naming the open debt the order names and the open high debt, with the command that closes one; `records units` lists the closed implementation orders of an area with their sealed grade, the grade of what was merged, the hours and the H of each review round (C-45).
- `cross_verify_run.py judge <order file>` prepares the second judgment of a unit whose lane is `cross-critic` and calls the outside review tool in one command: it builds the brief, the patches and the full texts from git, searches every byte it would send, sends nothing when a trace is found or something cannot be checked, carries the H of the round before into a confirmation round, and ends with the `review record` command to run next; `start`, `open` and `call` are as before (C-45).
- `devenv_engine.py pair start <order file>` (`scripts/pair_loop.py`) writes the texts of an implementation lane and a review lane and prints the two Agent calls, so the two run "commit, verdict, fix" up to a set last round without the main session between the rounds; it refuses an order a loop cannot run and changes no gate or hook (C-45).
- `scripts/run_detached.py` (`start`, `status`, `wait`) runs a command that outlasts a tool call's time limit apart from its caller and answers `finished` (with the exit code), `running`, `cut` or `unknown`, with the end of the log (see "Long Commands" in the README).
- The user can hold an installed clone to the live results: with the line `install: <clone> <repository>` under the new `## live-install` of `~/.claude/devenv.local.md`, `hook_read.py` lets a call move that clone only as `git -C <clone> checkout --detach <commit>` alone, to a commit whose last live result is green in that repository's ledger, and judges `claude plugin install` and `update` from a marketplace in that clone by its HEAD. Reads and `git fetch` pass; a refusal names the commit, the reason and the next command; a ledger that cannot be read and a wrong line refuse the move. Only the user writes the section, and `points` shows it. Without the section only three things change: `points` has the new row, the refusal of a permission change of the user rules file names the section, and a write list that also names a live folder as a worktree of its own no longer hides its paths from `## live-gate` (C-45).
- `devenv_engine.py next <order file | area folder>` (`scripts/next_step.py`) reads the records of an order and prints the one next step with its reason: a command, a lane to wait for, a point the main session decides, `done`, or `cannot tell`; an area folder gives one line per open order. It reads only and no gate or hook reads its answer; the usage record gains the script name (C-45).
- A test (`tests/test_dead_ends.py`) reads from the source the refusal texts of the hooks, of the order and structure gates and of the Stop checks (not the closing rows of `dispatch close` or the refusals of the other commands) and fails when a new one names neither a next step nor what would pass and is not listed there with its reason (C-45).
- `scripts/test_runner.py --changed <base commit>` runs only the test files that reach what changed since that commit, prints why each was picked (`--list` prints that and runs nothing), runs every file with the reason when it cannot pick, and exits 3 without running when nothing changed; a run without the option is as before (C-45).
- `scripts/test_runner.py` runs a file that failed beside other files once more alone (at most 3 per run, not timeouts): one that then passes is named in an `unstable` line, counted in the new `unstable <n>` at the end of the summary and does not fail the run (C-45).
- `scripts/improve_find.py` counts from the session records of a window where the hooks stopped a session (refusals, Stop blocks, return send-backs, engine commands that ended in an error), asks the present `hook_read.py` again about refused calls, and prints kinds and counts only; it writes nothing under `~/.claude`, so it leaves no usage record (C-45).
- An order can ask for a live result: the closure row `live` passes only when `dispatch live record <order file> <result file>` recorded, for the tip of its branch, a result of every scenario with no red and none not run, and `dispatch merge` holds the order to it; paths named in the project layer's new `## live-gate` (`live: <glob>` lines) make `dispatch order` refuse an implementation order without the row, and `dispatch plan` writes it. The results are kept in `live.jsonl` beside the seals, which the Stop check watches. A project without the section and the row keeps its verdicts and exit codes; the usage text names the new command, the failure line of a malformed closure row lists `live` among the kinds, and a branch with a tag of its name is now read under its own name by the seal and the close (C-45).
- `lanes settle <lane> [--verdict <path> [--from-file <saved return> --line2 <text>]]` handles one returned lane in one command: it records the verdict as `review record` does, writes the lane's `done` mark and names the waiting rows that waited on it, in at most six lines; run again it writes nothing twice, what `review record` or `lanes done` refuses it refuses with the same reason, and a subagent's call is refused like the other ledger changes (C-45).
- `dispatch close --triage r<round>:<commit | TD-n>=<H numbers>,...` closes an order whose second judgment from the outside review tool left H: each H goes to the commit that fixed it, with the last round of the first review recorded after it at H 0, or to an open `records debt` line of impact medium or low, and an H other than a stall or a document mismatch goes to the debt only on the user's answer for it. The user opens it with `judge-triage: on` in `## review-rounds` of the user layer; an option that is not open leaves a closed order closed. Only a verdict the runner's ledger holds is sorted, and only one closed form of a finding line reads as a stall or a document mismatch. A close without the option prints what it printed before (C-45).

### Changed

- `README.md` and `README.ko.md` are now a short introduction; the reference they held (commands, settings, exit codes, limits) is in `docs/reference.md` and `docs/reference.ko.md`, and the rules files and the lean skill point there.
- After a context stop block, every stop that a handoff of this session lets pass now says so in one line: the usage, that a handoff was saved after the block, and the usage that blocks again (with auto-compaction named when it may come first) or that none will in this fill cycle. The line comes neither at the end of the turn the block continued nor at a pass because `max-blocks` is reached; what blocks and what passes is unchanged, and nothing new is written to disk (C-45).
- The guard reads a `{` with no pair before many commas, an open quote before many blanks and a long word (not one of digits) without going over the same text again from every position, so a plain command with such a line is judged within the time limit instead of refused as `could not be judged`; the texts it reads and its answers are unchanged (C-45).
- While the two lanes of a loop (`pair start`) work, a lane that rests between two rounds no longer counts as returned, so a row that waits on it does not block the main session; when both lanes rest and no last return came, the Stop hook blocks once and names both lanes. After the last return `lanes settle <lane>` records every round of the loop in order and marks both lanes, and it writes nothing when an earlier round's verdict file is missing or the round ledger holds other rounds. For a lane outside a loop `lanes settle` without `--verdict` now records the verdict file the lane's prompt names when that file is there and not recorded, where it only marked the lane; the notice of finished lanes names `lanes settle` with that file in place of `lanes return`, for ten lanes at most. What `review record` checks is unchanged (C-45).
- The judgement of a subagent call is limited to 5 seconds of processor time and 30 seconds on the clock, where it was 5 seconds on the clock: a call that a busy computer or a slow git makes late is refused only past the 30 seconds, an endless computation is refused as before (`no decision within 5 s of processor time`), and a judgement that only waits is refused after 30 seconds. Two signals at once, or one while a failed judgement is named, no longer end the hook with an error (C-45).
- A Bash command run through `run_detached.py start --log LOG [--cwd DIR] -- <command>` is judged as the plain call `>LOG && cd DIR && <command>`, with the same answer and reason, and then as it is written, so nothing refused before passes; and a file or a folder copied into `<improve_root>/state` after a `cd`, through a link or with `cp -R` is judged by the name it lands under. The hook asks git once for a folder in one call, where it asked 8 times or more. The README names what stays open and the harmless calls this refuses (C-45).
- `dispatch close` no longer throws away tests that passed: a run row `uv run … --directory <linked worktree> … python …` that passed is kept in `run-rows.jsonl` beside the seals, and for 24 hours a close of the same seal entry at the same commit, with a clean tree and the same tool versions, shows it as `not run again`. A close whose only trouble is that `dispatch merge` moved the main worktree while its rows ran reads everything once more by itself and closes; a merge by hand, a failed row and a close with `--sorted` still end as `HEAD moved during the close`. `unstable <file>` lines of the test runner show in the close and stay in the closed marker, and the close `--timeout` that `dispatch plan` names for a C1 of every test file is 5400 (C-45).
- The goal, the blueprint and the READMEs say what the foundation is for now: a project changes values, adds items at named places and is to replace a device with its own tool; the two lanes of a looped unit pass findings directly; new controls are asked where they came from and when they go; and the list of what is not built yet matches the present. No code or gate verdict changes (C-45).
- A review call that another hook or the user refuses after the Agent gate let it through no longer holds its round for an hour, or without end past the cap: the reservation now names the call, and the next call of that key passes once the session record shows the refusal and no lane of the call exists. A lane that started, a call without a result yet, a named call whose session ended before its result was recorded and a record that cannot be read keep the reservation as before, and the refusal now says to send a lane that ended without a verdict, or of which nothing is known, a message (C-45).
- A Bash command that names the user layer file with the word `judge-triage` is refused as an edit of its `## review-rounds` section, a read that names both included, so that only the user writes the line that opens `dispatch close --triage`; and a finding line that holds `regress:` or `quote:`, in any spelling, does not read as a stall or a document mismatch by a `class:` in it (C-45).
- A reseal no longer hides what the lane changed outside the write list before it: the close of a resealed order compares a tree on a branch item of the order, or a linked worktree of the write list, with its first seal too, and each such path that is still changed, committed or not, fails as `changed outside the write list before the last reseal`; name it in the write list and reseal, put it back and reseal, or confirm it with `--sorted <tree>:<path>`. What the integration branch brought passes, and a close without a reseal is as before. The failure line of a branch rewritten after the seal now says what follows the reseal (C-45).
- `dispatch close` tells a check that failed before the rows (a return that lacks a `C<n>` line, a path outside the write list) at once: the run rows are shown as `not run: another check failed first; repair it and close again` and left out of the count of `close: FAIL <n>`; and a `grep -c` run row that expects `0` passes when the count is 0, though grep then ends with exit 1. A branch rewritten after the seal fails as before, and the failure line now also names the way out by hand; the order `dispatch plan` writes says that a fix pass adds a new commit and does not rewrite one (C-45).
- A Bash call every guard passed is asked one more question: does a command that is read for certain write to a guarded place from the folder it stands in? The folder is the call's own or the one plain `cd` commands lead to; the commands are a write redirection, 15 programs with a closed table of options (`rm`, `mv`, `cp`, `tee`, `touch`, `trash`, `sort -o`, `uniq IN OUT`, `zip`, the compressors) and a `cp -R` whose content lands in or over a guarded place. What is outside the table is not asked and keeps its answer: a loop, an uncertain `cd`, `xargs`, `rsync`, an option the table does not hold. The README names what stays open (C-45).
- The agents a workflow starts no longer add a `lane check could not judge: <id>: no meta <N> min after SubagentStart` line each to every stop, `lanes check` and `lanes table`; they stay in the lane list as before, and any other started agent without a meta file keeps its line (C-45).
- A main-session stop whose only problem is finished lanes' returns no longer blocks: it passes with one line on the screen that names each lane and its `lanes return <agent id>` command, writes no shown record and leaves the turn's block count as it was; a stop with any other problem, a block of the evidence check included, blocks and shows returns as before (C-45).
- The two review and four judge agent definitions of the bundle now take the `origin:` of an H finding as the place the input comes from (a call site, a line of a record, or the common retry a refused model makes next): the code line that mishandles the input is where to fix it and is not an origin, and a bypass someone has to build on purpose, such as swapping a function, is M (C-45).
- A teammate that runs in its own session is no longer refused a new task because the task list holds 12 rows: `hook_tasks.py` knows it by the team and member names in its transcript records; a subject over 80 characters is still refused (C-45).
- A subagent's Bash call is now held to the closed list (guard 14) only where a guarded name is run or written: a read, an `echo`, a commit message, a search text, a comment or a glob that reaches no guarded place passes, in any shell form, and so does a heredoc that only saves such text, a command after a verdict heredoc, and a change of the engine's source files in the repository; writing or deleting evidence by a path in a records area or with a program the guard knows as one that writes, running an engine script out of its allowed forms, changing the engine files under `~/.claude`, and what the guard cannot judge in a call that names a guarded place stay refused, and `sed`'s `w` with its file joined, `git --outp=` and `git grep -O` onto evidence are refused now. Not caught: a program's output received in a file and run in the same call, and a verdict outside the records areas given as a word to a program the guard does not know as one that writes; the README lists the rest. The main session is judged as before.
- While developer mode is on, every call the Agent gate, the return gate or the Stop hook judges now leaves one line in the usage record: the hook, `pass` or `block`, the time, the session, the folder and, in the new last field `reasons`, the fixed reason codes of a block (`retry` marks what came after one, see below; null in every other line), so the lines alone say how often each hook judged and refused in a period, and why. The codes stand in one table (`REASONS` in `scripts/usage_log.py`): a test gives every code by a real call and holds the codes written in the three hooks and the lane check to it, and a refusal without a code of its hook's row is recorded as `uncoded`. The line is written after the answer is out, no refusal text or name you gave is recorded, and no judgement, output or exit code changes. A call a hook does not judge leaves no line, and the other hooks leave none yet (C-45).
- A placed file listed under `## baseline-skip` no longer blocks the end of every main session turn only because it differs from the install record. When a listed file that the install record holds changes, is removed or appears during a session, that turn's end is blocked once with a text of its own, and once the check has written its new seal, the new content is what it compares with. A placed file kept with "Keep mine" and not listed, the devenv block of `~/.claude/CLAUDE.md` and the other evidence are judged as before, and so is a listed file at a stop without a seal or when the user layer cannot be read (the block then says so). A change to a listed file in a turn that is not compared (at or over the context block level, a user abort, a context-limit end) is not reported when that session does not go on (C-45).
- The Agent gate no longer runs a `## dispatch-check` command from a project layer file (`.claude/devenv.local.md`) that may have come with the repository: tracked in any case of its name, in a submodule or read by a linked worktree, a link, a folder laid out as a repository inside another, or a file a clone brought and only the index dropped. It refuses the call before any command runs, with the file, the reason and what the user does, under the new reason code `layer-not-own`; the doctor line `dispatch-check` warns about such a file. The user's own file runs as before, and a call where the project layer holds no command gets no further git question. A file of the user whose content the repository holds, for example one added once with `git add`, is refused until one line of it changes. The doctor gives each git question it asks to find the rules files and to judge ignore rules at most 10 seconds and says git did not answer where it gets none, and it reports the replay cases that need a new repository as `SKIP` where `git init` cannot run or does not end; the gates and the other hooks wait for git as before (C-45).
- A subagent may no longer remove or move the verdict files of its repository by folder or glob: an `rm` or `mv` that names no verdict but takes one away from a records area (`rm -r .improve/engine`, `mv` of a folder over it, `rm -f .improve/engine/*.md`) is refused under counter `guard` 22, in the repositories where the closed list holds. Only the forms the hook reads for certain are judged: a literal word or a glob of `*` and `?`, as an absolute path, from the call's folder before the first folder change, or from the folder of a leading `cd` to a literal folder. Every other form passes, so a copy made, entered and cleaned up in one call is not stopped. A folder with no verdict, another repository, a move into a records area and the main session's calls pass as before
- While lean mode is on, a `TaskCreate` or `TaskUpdate` call whose subject is over 80 characters is now refused, in subagents too (new hook `hook_tasks.py`): the subject is sent to the model again with every task reminder. Nothing of the refused call is saved, the refusal says how to send it again, and the same call with a shorter subject passes. Other task calls, and every one with lean mode off, are as before; a long subject already saved stays. `/devenv:doctor` replays the hook (`replay-tasks`) (C-45).
- `## baseline-skip` of `~/.claude/devenv.local.md` is now a guarded section like the other six: a session's Write, Edit
  or Bash call that would create, change or remove it is refused, in subagents too, so a session can no longer lift the
  block of a placed file by listing it, and `/devenv:setup` shows you the lines to write by hand. An edit made another
  way, yours included, blocks the end of that turn once, and a session open at the update blocks once at most when the
  section was there already. In the usage record a stop that an evidence file blocked now says `placed-listed` (a file
  on the list), `placed-record` (any other placed file or the devenv block) or `evidence` (the rest), `retry` marks a
  stop with `stop_hook_active` true and a hand-back of an agent the return gate denied once before in that session, and
  a stop no check judged leaves no line. A block text no longer mentions the list for a file only the bundle lists, and
  a block over a guarded section names those sections (C-45).
- The guarded sections of the user layer are guarded under its older name too: a Write or Edit that would change one in
  `~/.claude/handoff-rules.local.md` is refused, and the end of a turn compares the sections of the file that is read,
  so a section that comes, goes or changes because the other name is read now blocks that turn once. Before, a section
  that came with the older name during a session was not reported (C-45).
- A stop that cannot read the user layer, or finds it is no UTF-8, now says so in a notice and does not block for that
  alone. It compares every placed file of the install record with the last check and with the record, and the next stop
  that reads the layer compares its guarded sections with what was last read of them. When the session start could not
  read it, the first stop that does gives a notice instead of a block (C-45).
- While lean mode is on, a `TaskCreate` of the main thread is now refused while the task list already holds 12 rows, finished ones included, because every row is sent to the model again with each task reminder. `hook_tasks.py` counts the rows in the main transcript (the last reminder and the task calls that succeeded after it) and deletes nothing: the refusal names the finished rows, how many rows to take off and where work that only waits goes, and the same call passes once they are off. `task_rows` in `## lean-limits` sets the number, 48 at most. A `TaskUpdate` is never refused for the rows, and a call whose list cannot be counted goes ahead; `/devenv:doctor` replays the new cases (C-45).
- `handoff_state.py --resume` and `--carry` and `check_handoff.py` now end their output with one `read step: <path> offset=<o> limit=<l> (<title>)` line for each section of a step file their warnings and failures need, and `/devenv:resume-handoff` and `/devenv:handoff` read only those ranges; a warning that explains itself names none and opens no file, a case with no row in the table names the whole file, and no judgement, exit code or `continue:` value changes (C-45).
- The main session now gets a text a subagent wrote (a saved return, a `-verdict` file or a cross-verify verdict, a
  `.md` or `.txt` file it wrote in the last 14 days, never one git tracks) as a digest of at most 30 lines and 2,500
  characters when it opens the text whole with Read or `cat <file>`: it picks lines by how they start (the first and
  last lines, severities, `C<n>` rows, headings), shows each with its line number in the file, says how many characters
  a cut line leaves out, and always names every line it does not show. A Read of a part comes as it is up to 100 lines
  or 6,000 characters, and a refused whole Read names the way to the digest or to the text's outline and end. A message
  that asks for the text itself (`full text`, `verbatim` or its Korean forms) lifts this until the next message or for
  60 minutes, a subagent always gets the text, and the new `lean-limits` keys `lane_file_lines`, `lane_file_chars`,
  `lane_range_lines` and `lane_range_chars` set the limits.
- Where lean mode is on, a main session's Agent call that names an order file and has a prompt over 800 characters goes
  ahead with one line next to its result: the prompt's length, the limit and what belongs in the call. The gate
  refuses and lets through the same calls as before, and the lean skill's rule 2 gives the same limit. The prompt
  already written stays in the context, and nothing makes the next call shorter.
- A Bash command that opens a text a subagent wrote among other commands (`cd … && cat`, a pipe, `sed -n … ; ls`, several files) and prints over 4,000 characters now comes, on the main thread with lean mode on, as the start and the end of its stdout within 3,000 characters and one line that names the lines between and the saved full output; no line is lost, no command is refused, stderr comes as under the general limits, and a command that runs `python` or `uv`, a name made from a variable, a turn that asks for the `full text` and a subagent are as before (C-45).
- While lean mode is on, a subagent's final reply at SubagentStop, outside a peer handoff turn, that is no pointer (no `return file:` line, or a type without the pointer rule) and is over 1,200 characters now goes back once when the gate has saved it and its definition has the new frontmatter line `devenv-return-core: 1200`, which all ten baseline definitions now have; before, the limit was 2,500. The whole is saved first and the shorter return names it in a `full text:` line. A `return_chars` under 1,200 still wins, a rewritten return passes at any length, and a review's verdict-file reply over this limit alone still has its evidence fields checked, in the same send-back. A type without the line or with another value, a reply that could not be saved, a pointer, a peer handoff turn, a SubagentHandback report and a project with lean mode off are judged as before. Run `/devenv:setup` to bring the installed definitions up to date.
- A Bash call that only reads is no longer refused as a write of a guarded place because it holds a harmless word: an
  assignment to `TZ`, `LANG`, `LC_…` or, standing alone, to a one or two character upper-case name, `[`, `test`, or a
  `printf` that sets no variable. Such a call is asked again without the word and passes when that text passes and
  every command of it is a read or a python script file (`P=/usr/bin/python3; $P x.py <path>` too); so does a text that
  is only saved to a note (`.md`) and names a guarded path or holds backticks, a review lane's verdict included. A call
  with any other program beside such a word stays refused (C-45).

## [2026.12.23-3] - 2026-12-23

### Changed

- Every engine script run as a command now leaves one line in a monthly usage record, `~/.claude/state/usage/<YYYY-MM>.jsonl`, while developer mode is on: the script's name, its subcommand from a closed table, exit code, time taken, session, folder and the engine script that started it. No argument, output or environment value is recorded, except two from the environment: the session id when it is a UUID, and the calling script's name when it is in the table. What a script prints and its exit code do not change, also when the record cannot be written. `DEVENV_USAGE_LOG` set to `off` stops the record and an absolute path moves it (`scripts/test_runner.py` sets `off` for the test files). Only the `__main__` line of a script records, so a check that a hook calls inside its own process is not counted as a command, and the tests fail for a new command script without the record or a subcommand missing from the table (C-45).
- The blueprint, README and `CLAUDE.md` sentences that no longer matched the code are corrected, with no change in behavior: the guard list of section 7 now includes the closed allow list, the idle and evidence checks and the other refusals that were missing, with their limits, the second job of the goal table reads "Partly", and lean mode's default, the handoff folder, the reasons a reply is sent back and the hooks that run with lean mode off are stated as they are (C-45).
- A waiting row can now wait for a background run by its id: the new blocker kind `run` (`add <name> --blocker run --evidence <run id>`) holds at a stop while the stop input's `background_tasks` lists a `shell` entry with that id and status `running`, with no expiry and no renewal count, and blocks once the run ended (the reason names its status) or is not listed (the reason names the runs that are running); a stop input without the list shows a notice and does not judge it for `declared-minutes` from the name's first `run` add of the session, then it is invalid, `add`, `defer`, `table` and `check` show it as unjudged, an empty evidence or one with whitespace is refused, the idle check's block names this way out, and the other seven kinds and the idle check's condition are unchanged (C-45).
- The SessionStart baseline update now writes nothing, and says so in one line when the applied version differs, in a session whose plugin folder is not the one the install record (`~/.claude/plugins/installed_plugins.json`) names for devenv (a `--plugin-dir` development copy), so such a session no longer replaces the shared agent definitions and the placement record; with no devenv entry in the record the update applies as before, an unreadable record or an entry that cannot be chosen counts as a different folder, and `/devenv:setup` is unchanged (C-45).
- The cross-verify runner now counts an H finding line that carries one round tag (`[H new]`, `[H not closed]`, `[H same cause]`) right after its head or at the very start of the line, so such an answer is no longer refused as `bad-shape` (an answer with a tagged line must then match line 2 grade by grade; one without a tag is matched on the sum as before), and a relative or missing `--area` prints one `notice:` line naming it; five refusal texts now say what happened and the way on: the outside review tool note (make the `.xv` folder first), the review round cap (only the exact label in the dialog counts; the user may raise `rounds:` in the user layer), the evidence send-back (the reply's count line follows the fixed line 2), and the close's `HEAD no longer holds the sealed commit` (merge, or `--reseal`) and `seal is newer than the return` (the lane writes the return again), and the order check's closing-head line names the English heads too.
- Three guidance sentences now match behavior merged on 2026-12-20: the executor definitions tell a command that can outlast the tool's time limit to be split into foreground calls (a subagent's `run_in_background` is refused), the cross-verify skill reads the records root as `rules_layer.py paths` prints it (local project file, tracked file, user file), and the README says to make the `.xv` folder first when it is missing (C-45).
- The test runner (`scripts/test_runner.py`) now stops a file at 1800 seconds by default (was 600; `--timeout` still sets it), so a slow test file on a heavily loaded machine is no longer cut off as `timeout` at 600 seconds; when the run goes through `dispatch close`, give `close --timeout` a value above the run's time, because the close stops each row at its own limit (900 seconds by default).
- The project layer's `## paths` and `## grade-gates` may now stand in the tracked project file `.claude/devenv.md` of the main worktree (read also from a linked worktree, never outside git), so every clone gets the repository's records place and gate paths without a local file: each section is read from it only when the local `.claude/devenv.local.md` holds no such section, the user layer stays below the project layer key by key in `## paths`, no other section of it is read, the guards that place the review ledgers, seals and records areas read it too, `points` marks it inside the `project:` cell of the two points and counts its other sections in one line, a local section (an empty one too) that hides the tracked one is named in one `order: note:` or `paths` warning line, and this repository now tracks its own `.claude/devenv.md` (C-45).
- An H finding now needs an evidence field: the six review and judge definitions define H as a finding with `regress:`, `class:` (data loss, secret, gate opens wrongly or stall) with `origin: <path:line>`, or `quote:`, ask for the narrowest fix, and in a confirm round answer the fixed H list; an H finding is one line `{H, …}` with its field in it, its closing `}` ending the line but for one mark. The return gate sends a review lane back once, from a stop it would otherwise pass (a stop already continuing after a send-back passes, so a chain is sent back at most once), when its verdict file says H 1 or more on line 2 and its `{H, …}` lines are not as many as that H or one has no field, naming line numbers only. `review record` still records line 2 as it is and refuses no verdict for its findings, so an H left without a field holds the close; verdicts with H 0 and structure verdicts are not checked.
- A project may now name the outside review tool as its second judgment (`lane: cross-critic` in `## second-judgment` of the project layer; the value is no longer refused): the Agent gate then refuses every second-judgment call with fixed sentences that name the cross-verify runner, its area, `review record` and the main session's two checks around the runner (the work folder search before `call`, the events file before `record`), and reserves no round; `review record` takes each round of a `-judge` key, the gate on or off, only when the runner's ledger `<name>-judge-xv-ledger.jsonl` (round N: `<name>-judge-r<N>`) in the dot folder `<verdict folder>/.xv` holds exactly one completed stage 1 line whose `answer_sha256` is the sha256 of the verdict file, the verdict file's round is the next one, and the round passes the Agent gate's cap, exemption and structure-review judgment (it copies the runner's output `<stem>-xv-codex-1.md` in when the file is not there yet, those bytes passing the same check), and refuses a unit name outside the runner's form `^[a-z0-9][a-z0-9-]*$`; the evidence guard (`hook_read.py`, counter `guard` 21) refuses any session's Write, Edit or Bash write of `*-xv-ledger.jsonl`; the stage outputs are not guarded, so the skill's rename of an output it did not accept works as before. Another lane value keeps the reservation rule as before.
- The closing check (`dispatch close`, X4) now takes each of the return's two closing lines when it starts with the order's Korean closing head or with the English head the agent definitions ask for (`Key decision and why`, `Order wrong or better way`), mixed or not: a lane that ends its return as its definition says no longer fails the close with `return lacks`. With neither head the failure lines are unchanged; a test pins the English heads to the `## Return` section of the executor definitions.
- The PreToolUse guard (`hook_read.py`) now refuses a subagent Bash call (one with `agent_id`) that sets `run_in_background` to a true value, lean mode on or off (counter `guard` 20): a lane that ends its turn while its own background command runs is not woken when it ends. The reason says to run the command in the foreground and wait, raise the timeout or split the run, and end a process started inside a foreground command before returning. Main session calls and subagent calls without the flag are judged as before; the Monitor tool and a shell `&` or `nohup` are not covered.
- `handoff_state.py --resume` no longer stops a resume that was given a continue argument (`--c`, `--continue` or the legacy Korean word) for unrecorded messages or unrecorded work after the handoff: `continue:` is `yes (<token>)`, the message and work WARNING lines and their lists are printed as before, and `/devenv:resume-handoff` handles those messages and that work first (the messages as the latest decisions; the work counted as done, a dispatched lane checked and never dispatched again) and then runs `Exact Next Step`; when the `AFTER HANDOFF:` block ends with `… and N more` it runs the script once more with `--after-all`, shows the full list and continues. Without a continue argument, and with `project mismatch`, `handoff folder refused` or `newer handoff skipped`, `continue: no (...)` is unchanged.
- The return rules of a structure verdict live in one constant of `review_rounds.py` (`STRUCTURE_RETURN_RULES`): the structure gate's refusal and `review record`'s `next: structure review` line end with a sentence naming `dispatch_check.py plan <area folder> <unit> --role structure` (after `cd <toplevel> &&`, the record run there too, when the ledger they read is not the current folder's repository's) and those rules, and that new command (main session), for every unit with no `/` whose key `<unit>-structure` is a review key (for any other the gate and the line give only the reason and that the ledger key needs correcting), prints the `Verdict file:` line from the round ledger of the current folder's repository (the gate's and the record's), the rules (the pick names one of the distinct option numbers 1 to 99, no option or cost holds the again phrase or a second cost label, and the whole `review record ... --from-file ... --line2` command, also for a return sent back for length) and a return template with a finding line per H of each counted verdict, refusing with one line a unit that does not need a structure review, a ledger it cannot read or an entry at the path; the six review and judge definitions and the cycle skill say that the order's return rules take the place of their own for a `-structure` key.
- The C1 row of `dispatch_check.py plan` now also runs every `tests/test_*.py` of the tree that names a path of the write list that is no test file (a test file is a `.py` with a test name under a test folder, so `scripts/test_runner.py`, `tests/helper.py` and fixture data are named) by its file name, and the stem of a `.py`, as a whole word (a file that cannot be stat'ed or read too), `test_crossplatform.py`, `test_docs.py` and `test_baseline.py` for a code path under a `scripts` folder at any depth and `test_docs.py` for a `.md` path (each only when the tree holds it), after the files it ran before and in name order, with one `plan: C1 adds …` line that gives the reason; when files are added and C1 with them comes to more than half of the tree's test files (planned `tests/test_*.py` counted, any name), or an added name is one `--only` cannot take, C1 runs every test file with no `--only`, and the line and the template name the close `--timeout 2700` it needs. A test that reads or changes the script a unit changes no longer stays out of the closing run and fails only after the merge.
- `hook_read.py` judges a Bash write target with `..` in it both as written and with its `.` and `..` folded (the home sign, `$HOME` or `/` kept as the first part; a `..` above `~` or `$HOME` is judged as written), and reads the target folder of `cp`, `mv`, `install` and `ln` given as `-t DIR`, `-tDIR`, `-vt DIR`, `--target-directory[=]DIR` or a prefix of it as the folder and `DIR/<name of each source>`, words after `--` as operands and install's `-g`, `-m`, `-o` and the long value options as taking a value. The options are read once (`copy_operands`) from the words as written, so `-T` is no `-t` and `-S` takes a value (a command whose words as written cannot be matched is judged in both readings and with every operand as a target, never by an exception that ends the judgement; a quoted name with a blank stays one name); the reading only adds refusals to the rules that judge the last word, so nothing refused before passes now (a copy out of a guarded place stays refused, a copy out with `-T` passes), and `ln`'s sources under a target folder option are judged as links. The same reading serves the state folder rule and the removal guard's copy target; a relative `./home` is no home sign. A link placed earlier, a `..` above the home, a relative name from the working folder, GNU tools under a `g` name, `cp --parents` and a folder as the last word without `-t` stay not refused.
- The state block of `handoff_state.py` (`/devenv:handoff` and `/devenv:resume-handoff`) now has a `worktrees:` clause when the repository has more than one worktree (per worktree: branch, HEAD, staged / unstaged / untracked counts and the `write-tree` id taken from a copy of the index file with an object folder of its own, reused only while the SHA-256 of the index file's content is unchanged; read-only, 2.6 seconds in all (the worktree list included) and 1.9 seconds per worktree, more than 40 worktrees fold the clean ones into one line; a worktree not read in time shows its value from `~/.claude/handoffs/.state/<project>-<hash>.worktrees.json` as `(stale <time>)` or `(not read)`, a damaged or oversized cache, or any record that does not match the one strict record format, is dropped with one `WARNING:` line, two runs' records are merged field by field (values of the later read, the later attempt time), and the next run reads the least recently tried worktrees first) and a `recent returns:` clause (name, size and time of this session's last 10 saved returns, never their content); the returns scan shares the 2.6 seconds and says so when it stopped before the end of the folder; the two clauses are at most 60 lines and 6000 bytes (measured in UTF-8 bytes, escaped names included), which keeps the block below lean mode's Bash output limit, and a failure gives one `WARNING:` line and no other change. If git or the file system stalls, the block can still run past the 2.6 second budget. Its git calls now all use `--no-optional-locks`, and the diffstat comes from `git diff-index`, so a state run no longer rewrites any index file.
- The lane ledger commands now find the session folder in `projects/` of `CLAUDE_CONFIG_DIR` first and in `~/.claude/projects/` only when that holds none of the session (a main transcript only as a file, a subagents folder only as a folder), so a lane without a name is paired by its meta description where the configuration folder is moved; `done --stopped` trusts the main transcript read only when it is the one main transcript of the session in its own `projects` folder, and a `busy` blocker naming a file under `projects/` of `CLAUDE_CONFIG_DIR` does not hold; an exact agent id now names its own lane before a name, an agent id prefix or a description equal to it, in every command as in `return` (a waiting row is still bound by its name first); two or more lanes after a row that match only by description are now ambiguous, whatever their state (the row stays waiting and its block says `ambiguous` with the ways out as runnable commands, a `lane` or `files` blocker naming that description does not hold unless a `lane` blocker names a waiting row, whose refusal, also for `--needs`, a cycle or a chain too deep, then names the agent ids of the lanes with that description, `done` and `pending` by it exit 2 on one line and `return` of such a row exits 2), where one of them was picked before, and `check` advises `done` and `pending` of every returned lane by its agent id; and a `description: required` line in the project layer's `## naming` makes the Agent gate refuse a call without a name of a type that pins both model and effort whose description is not `<task>-<model>-<effort>` with the values that run (the user layer's line and another value give one `WARNING:` line; a model that runs with no name token, such as `opus[1m]` or a Bedrock id, is not held, and the first such call of a session gives one `WARNING:` line naming that model, remembered under `~/.claude/state/agent-naming-off/` only once it is shown, which a tool call may not write; the rules files are read only for such a call whose description is off the rule, an unreadable project layer refuses it with the file's path, an unreadable user layer warns, and the user file is never read as the project layer), while with the variable unset the transcripts found and without that line the gate's judgement are the same as before.
- Where `CLAUDE_CONFIG_DIR` moves the configuration folder, `/devenv:setup` now also places copies of the `agents/`, `rules/` and `commands/` files of the chosen groups and of the CLAUDE.md block in that folder, so that Claude Code there lists the tier agent types and reads the rules (run `/devenv:setup` once more if you set up earlier) as a separate step after `~/.claude` is placed, so a copy that was edited, is a link, cannot be read or written is left as it is with one `copy-note:` line and never stops or rolls back the `~/.claude` update; the version update refreshes them by the folder setup recorded, the doctor warns with one `baseline-drift` line for each copy that is missing, differs or is old, and the engine, the state and the Agent gate (which reads only `~/.claude/agents/`) stay in `~/.claude`; with the variable unset, empty, relative, missing or naming `~/.claude`, and with `--home`, the placed files and the record are the same as before.
- `/devenv:handoff` now requires a `resume-from: <working tree or tree=none> · <return file or none> · <remaining steps>` key on every `Live subagents` item when the handoff is written (new check `contract-resume-from`; a session id that is a UUID and a caller other than `handoff_state.py`), and `/devenv:resume-handoff` prints that value under each `lost` `live subagent:` line, with a `WARNING:` line per such item (at most 3, then `… and N more`) that makes the briefing read the re-dispatch rule, so a cut-off lane is picked up where it stopped; runner and scheduled items, a check without a session id and the reading of older handoffs are unchanged.
- `/devenv:handoff` and `/devenv:resume-handoff` now look for the session transcript and the subagent transcripts in `projects/` of `CLAUDE_CONFIG_DIR` first (when it names a folder; `~` is expanded) and in `~/.claude/projects/` only when that has none, so a moved configuration folder no longer ends in `transcript not found` and `lost (no transcript)`; with the variable unset the transcripts found are the same, except that a transcript reached by two links to one file is now counted once instead of twice, and the exception record (`review_exempt.py`) still reads `~/.claude` only.
- The engine defaults of `/devenv:cross-verify` are now `opus` at `xhigh` for the Claude reviewer and the astra 6.3 model at `medium` for the Codex reviewer (the Claude default no longer uses the costly alias); `/devenv:cross-verify` reads only `## cross-verify`, so its Codex effort starts at `medium`, the skill's effort ladder raises it one step for a gate, hook or state change, and `codex-effort` in that section changes it by hand. The cross critic question of `/devenv:setup` shows the same values as recommendations through the new read-only `cross_critic.py recommend` (Codex effort `medium` or `high`; its answer is saved in `## cross-critic` only), and setup asks a fifth question, the second judgment lane (the engine default lane is recommended; another lane is shown as two lines for the project file and never written).
- `baseline/files/rules/subagent-model-routing.md` shrinks from 15,063 to 13,186 bytes: the Enforcement paragraph, the pin and exemption sentences of principle 2, the naming and unpinned-spawn sentences of principle 5 and the lowered-grade sentence of the order check are left to the Agent gate refusals and the plugin's README (Agent Gate and Order Check; the grade scale stays); every other rule stays word for word, and `tests/test_ruleslim.py` pins it.
- The return gate limits a teammate's peer handoff turn to `peer_return_lines` and `peer_return_chars` (5 lines and 300 characters by default, new `lean-limits` keys) at SubagentStop: only when the teammate's transcript shows that every message it received in the turn came from a known peer, that it sent nothing to the main session, and that it sent to a known peer after the last one; such a return skips the check mark and pointer tests, and any doubt keeps the usual judgement.
- `/devenv:handoff` loads about 9 KB instead of 52 KB when it is called: `skills/handoff/SKILL.md` keeps the procedure, the script calls and the do-not lines, and six files under `skills/handoff/steps/` (collect, live, write, format, gates, fix) hold the step details, the file format and the failure handling, each read at its step; the text and the rules are unchanged.
- `/devenv:resume-handoff` loads about 16 KB instead of 29 KB when it is called: `skills/resume-handoff/SKILL.md` keeps Steps 0–3 whole, the Steps 0–3 table, the briefing format and the always-needed rules, and two files under `skills/resume-handoff/steps/` (brief-notes, exceptions) hold the rare briefing cases and the warning and exception handling, each read in Step 4 before the briefing only when the script output or the handoff shows its case; the moved text is unchanged.
- The removal guard (guards 4, 10 and 14) now judges a removal behind wrappers the shell reading is sure of (`timeout
  5`, `sudo -u X`, `env -u X`, `exec -a X`, `doas`, `nice` and the like; `xargs` stays) as the same removal without
  them, so `timeout 5 git clean -fdx` or `sudo -u me find .improve -delete` is refused as the bare command is (one
  blank stays where a wrapper is taken off unless a blank is already there, so `true&env >x cat` is read as
  `true& >x cat`); a
  wrapper inside a text handed to a shell, a call the reading does not know as a whole, `env -C`, `sudo -D`,
  `env -S`, `doas -C`, a wrapper option or time outside the reading's table, a wrapper with no command word, a
  wrapper word to take off that holds `$(` or a backtick and a call of more than 8,192 characters or 200
  commands keep the old judgement; a large call with many here-strings or `git clean` pieces is judged in less
  time.
- `dispatch plan` now writes the frame of an order whose goal review still has H left on its latest round, with one `plan: note:` line that says what opens the seal at that grade (`dispatch order` refuses it as before); an H 0 goal verdict passes `dispatch order` and the close only as the round ledger's last round of its key, but for the bytes the closing order's own seal holds, so `plan` writes nothing for an H 0 verdict not recorded; and `dispatch merge` and a Completed row of `records add` are refused after a close of a closed order that did not pass, whatever stopped it (the close first marks the closed marker `undone`), until the order closes again (C-45).
- The Codex model of `/devenv:cross-verify` and of the cross critic can be the family name `astra`: it stands for the newest astra release in the model list Codex keeps, `resolve` and `get` print that release, and `set` stores `astra` as written. Without `codex-models`, `/devenv:cross-verify` now uses `astra`, so the default follows new releases, and `cross_critic.py recommend` recommends `astra`. When the list gives no release, the former default, astra of release 6.3, is used with a `WARNING:` line. A saved exact model name is unchanged; write `astra` in its place to follow new releases. An exact older name in a call is refused when a newer release is the default: list it in `codex-models` to use it (C-45).
- While developer mode is on, every call of a devenv skill by its full name, typed by the user or made by the model, now leaves one line in the usage record (`~/.claude/state/usage/<YYYY-MM>.jsonl`): the skill's name, `typed` or `model`, the time, the session and the folder, and no argument or conversation text. The new hook `scripts/hook_usage.py` (`UserPromptExpansion`, and `PreToolUse` of the `Skill` tool) says nothing and exits 0 whatever happens, so a skill call is never changed, and a new skill folder is recorded with no other change. The doctor replays both registrations. A typed skill is not recorded by a Claude Code without `UserPromptExpansion`, a call the model makes without the `devenv:` prefix is not recorded, and a skill an agent definition preloads is not counted as a call (C-45).
- The user layer can set the review round cap for one repository with the line `<absolute path>: rounds <n>` (1 to 10) in `## review-rounds`, by the path rules of `## project-off`, so raising it there leaves every other repository's cap as it is; the project layer may still only lower it. A wrong line and such a line in a project file are not applied and warn; more than one line for one repository warns, and the lowest of their valid values and of `rounds:` is the cap, so a wrong or doubled line never raises a cap the user lowered. The Agent gate, `review record`, `review status`, the close check and `points` read the same value, and the gate's refusal at the cap names the line for this repository. A `## project-off` line whose path is a link loop is now dropped with a warning and no longer stops the reader. The blueprint, README and `CLAUDE.md` now name the one exception to "a setting that loosens a guard is read from the user layer only": the project layer's `lean-limits`, up to 4 times each default (C-45).
- A report turn now lets the main session read the repository's own handoff (`.devenv-handoff/sessions/`) by the ranges of its read plan (a range over the ordinary size limit is refused as in any turn), and with no usable plan judges it as usual when the session's folder is in that project; an implementation tier's Write or Edit of a verdict file is refused in every records area (the default `.claude/reports` and the `records_root` a project sets, in a linked worktree too), not only under the improve root (C-45).
- Both READMEs now open with the four problems and their answers, a table of the ten modules, the flow of one request, what the hooks enforce, the evidence, a quick start and the current status; the earlier text follows unchanged, with the install lines and the contents under a new section on how to read the README.

### Fixed

- `/devenv:handoff` and `/devenv:resume-handoff` may now read their own `steps/` files, `~/.claude/devenv.local.md` and `~/.claude/handoffs/` without a permission prompt: a session with default permissions was refused those reads, so a handoff was not written (C-45).

## [2026.12.08-3] - 2026-12-08

### Changed

- The subagent closed allow list (guard 14) now reads the options of `python` (`-I`, `-B`, `-u`, then `-m`, `-c`, `-`)
  and `uv run` (`--no-project`, `--frozen`, `--directory`, `--python`/`-p` with a version) with a closed table: an
  option's value is no longer read as the script, any other option (`--with`, `--project`, `--cache-dir`, `--index`
  and `--reinstall-package` included) is refused with `option not in the table (<option>)`, table options such as
  `uv run -p 3.13 python <runner>` now pass, and `-m json.tool` with an output file is refused; a bare
  `timeout <number>` prefix is taken off as `nice` is.
- A refusal of the subagent closed allow list (guard 14) now says after its fixed text `Refused here:` and
  every kind the command hits (for example `variable assignment`, `$ character`, `group or brace`,
  `segment not on the list (timeout)`), so a lane can fix the command in one try; which calls pass or
  are refused does not change.
- The subagent closed allow list (guard 14) now takes an `echo` segment by its bare name whose words hold only ASCII
  letters, digits, quotes, `_-.,:/=+%@` and `$?` (none starting with `=`, on no side of a pipe, naming no guarded
  name itself; none in a command that holds a folder change the guard cannot follow, such as `cd -`, `popd` or a
  `cd` or `pushd` with more than one word after it), and its refusal text says so; every other refusal stays.
- The return rules of review and judgment lanes in the `cycle` and `lean` skills and the README now say what the agent
  definitions' `## Return` section says: line 1, line 2, the two closing lines, the check marks, a verdict written by
  a heredoc into the `Verdict file:` path, the text between `--- verdict ---` and `--- end ---` when that write is
  refused (the main session writes it to the file as it came), and the structure review lane that writes no file and
  returns the whole verdict. Text only: no script or agent definition changes.
- A subagent's Bash guard takes three more calls. In a project with seals: `uv run <engine script>.py ...` and
  `uv run --no-project <engine script>.py ...` (the script the very next word, not an option) judged as with a
  `python` word, and a `cut` segment by its bare name. In every project: `dispatch_check.py plan <area folder> <name>
  --role review|judge|goal` (`--role` after both names, with `--dry-run` once or `--home <dir>` only). Every other
  refusal stays, a heredoc body is judged as before, and no refusal text changes.
- `dispatch plan <area folder> <name> --role review|judge|goal` prints the `Verdict file:` line of a review lane's
  order, with the round chosen by the engine from the verdict files of the same key in the area, and one fixed line
  that leaves the return to the lane's agent definition and keeps line 2 `H n · M n · L n` in an order that writes the
  return rules again; it writes nothing. `plan` without `--role`, the Agent gate and `review record` judge as before.
- A structure review call that passes while a round of its unit is reserved and unrecorded gets one advice line, first
  in the list, with two facts: that round is reserved and unrecorded, and the N check refuses structure lanes not
  started after every row of the unit. The N check's refusal of a lane started not after a readable row time and the
  changed-while refusal of `review record` say that if the gate refuses the new lane for the refused lane's running
  round, that refusal says how it clears; the gate's refusal of a running `-structure` round says what to do if that
  lane was refused by the N check as started not after a row (wait for the lapse or ask the user to clear the running
  rounds file, which clears every key's rounds; past the cap only the user). No call is judged differently.
- `devenv_engine.py points <toplevel>` prints every override point with the answer its reader gives, a mark per
  layer (`project:` and `user:` with `none`, `set`, `set (not read here)` as the point's reader picks its layers, or
  `unreadable` for that layer only; `set` does not mean the lines apply) and what happens when it is left alone; a
  free-text point shows `set (<n> lines)`; a point whose command stops, whose reader fails or whose mark cannot be read
  counts in the last line `points: <n> invalid`, which is always there, and the rest goes on (exit 0). `init-project`
  prints the same table after the sample (an output that cannot take it gets none of it, and one stderr line), the
  sample lists each point's phrase, the README tables hold one row per point (26) from the same phrases, and
  `priority` is an entry command too. It only shows; nothing asks for a value or writes one.
- Lean mode is on by default: a project with no entry in `~/.claude/state/lean-mode.json` (and a missing file) is on,
  `/devenv:lean-off` records `on: false`, and `/devenv:lean` removes it; the state file is guarded like the hooks' own
  state and an unreadable one is judged as on; while a project is off, every session start tells the user. A project
  turned off with an older version is on again: type `/devenv:lean-off` there once more.
- The return length hook masks the saved return and the head of its return record: provider token forms, private key
  BEGIN and END markers (the rest of the line stays), and after a BEGIN marker each base64 part of 40 or more
  characters with an upper case letter, a lower case letter and a digit; a body without a BEGIN marker or cut under 40
  characters is not masked. The length check, the send-back and the save size limit read the return as it came, a
  Stop that shows the record says how many lines of the return were masked, and a masking that fails saves nothing and
  records a fixed head instead of the return.
- The return length hook saves every subagent return in every project, lean mode on, off or unreadable, so
  `review record --from-file` and the lane ledger's return records work without lean mode; only the length check
  stays tied to lean mode. In a project with lean mode off, each full return now stays under the home folder for 14
  days too.
- Role lanes: the baseline bundle holds the engine's default table of role lanes (`scripts/devenv_lanes.txt`, one
  `<role>[@<grade>]: <type>` line per key, placed with the delegation group), the project layer's `## lanes` replaces
  only the keys it writes, `devenv_engine.py lanes-for <toplevel> [--grade <n>]` prints the type, model and effort of
  each role or stops (exit 3, the file and the line named, no fallback), and `dispatch plan` fills the template's role
  line with the grade's implementation lane and prints `lanes:` lines, keeping the placeholder with a reason when the
  lanes cannot be read.
- The close's area check takes this order's structure verdict (`<name>-structure-verdict.md` and its `.r<N>` rounds)
  as a verdict of this order: new since the seal gives no line, changed since the seal fails; the records the main
  session writes after the seal are named `main-<name>…` (such as `main-<name>-followup.md`).
- A returned lane no longer needs `lanes done`: the return length hook writes a return record (an engine id, the
  head of the reply, the saved path) for every reply it takes, a Stop that blocks shows the heads of up to three
  recorded returns and writes a shown record for each right before the block goes out, and from the next stop on
  those returns count as handled; a return without a record still needs a hand mark, and a record without a
  readable head gives one notice instead of a block.
- `dispatch plan <area folder> <name> --tree <worktree | .> --paths <paths> [--raise <grade>] [--dry-run]` reads the
  proposed grade of the write list it builds with the function `dispatch order` uses, prints the procedure of that
  grade as `procedure:` lines (role words; the one lane named is the second-judgment lane the rules layer resolves),
  and writes an implementation order template (header block with a role line to fill, write list, closure rows,
  return format) once, only after the template, with sample values in its
  placeholders, passes the order check from memory but for its goal verdict; `dispatch order` and the close's
  check fail an order with a placeholder of that list left, and a subagent may run `plan` with `--dry-run` only.
- `dispatch order` proposes a grade for an implementation order from the paths of its write list and widening lines
  and prints it as one `grade:` line (fixed words and numbers, handed on by the Agent gate); a header grade below the
  proposal fails without a lowered-grade line, the paths are read as the close reads them (a path under a named tree
  against that tree, any other absolute or `~` path by its text) and only a path with a placeholder or an item that
  cannot be read fails, gate paths come only from a project's `## grade-gates` `gate: <glob>` lines (a glob ending
  in `/` covers its folder; the engine's gate module list and the warnings W1 to W3 are gone, and the
  ambiguity line is no longer required or read), a grade ④ order is sealed only on a goal review with H 0 while a
  grade ③ order with H left passes on its main note and ledger record before the round cap too,
  `close --order-amended` works the grade out again, and a seal records only the order bytes the checks read.
- `dispatch merge <order>`: the engine merges the one branch of a closed order with a merge commit it makes itself
  (`git commit-tree`) and moves the branch to only from the previewed tip (`git update-ref` compare and swap, the
  working tree following), checked against the tip, worktree root and paths its closed marker now records
  (`common`, `branches`, `list`, `auto`), and puts a merge record and its done line in place beside the seals in one
  replace; the close of an order open since before that merge confirms on its own the branch and path lines and the
  lane worktree line the recorded merge brought (`close: CONFIRMED (auto: engine merge ...)`), reads the tree's
  status, branch and tip again after its rows, and a closed order masks with the write list its close checked. The
  engine's git calls do not read replacement objects, and blueprint section 7 states what the closing check and the
  lane check guard against. A close made again keeps its first close time (`first_closed`), a tip with changes not
  committed in its tree is no merge basis, and a tree HEAD that cannot be read cannot be checked. The merge basis is
  read after the close's rows, and a tree with a file git neither tracks nor ignores gives none either (`untracked`);
  a tree HEAD that moved during a close fails it, with or without merge records; a merge that loses the branch move
  to the same commit is never set back. A merge by hand, with a conflict or of several branches fails as before until
  `--sorted`; `.gitattributes` merges `CHANGELOG.md` lines with the union driver.
- `review record` of a structure verdict: a call that stops with an error after it copied the verdict file and
  before its ledger row was written (a ledger or kept copy that cannot be opened, read or written, or a verdict with
  H that landed meanwhile) removes that file itself, so the same record command, run again after the cause is
  fixed, records without a hand. It removes only the file it made (checked by device and inode, so a file another
  writer put there stays), never a file that was there before the call, and never one whose bytes already have a
  ledger row under the key; then, or when the ledger cannot be read or the removal fails, the message that tells the
  user to remove the file stays. A copy that cannot be written whole is removed where it was made. Not covered:
  errors that are not stops (an unexpected exception) and a failure while the row is being appended, which leave the
  file as before. `review status` shows the first 12 digits of each row's sha256, so a file left behind can be
  compared with the rows (`shasum -a 256 <file>`); the refusal of a changed verdict count also names a new review
  lane.
- Documents: the goal sentence opens `CLAUDE.md`, both READMEs and the blueprint; a goal-to-device table with the
  state of each job, a blueprint section 6.9 from order to close, and a list of what is not built yet were added.
- Agent gate: an `Order file:` value that holds `-order.md` is judged by the file it names: it must be a readable
  regular file ending in `-order.md` whose every name is written as its folder lists it, so text stuck to the path,
  a missing file and a name in another case than on disk are refused, and a path with a space passes.
- The structure gate's refusal for two or more user-open lines names the file the one line belongs in (a
  devenv.local.md).
- README: the seal note's last words (run `close --dry-run` on the return) and the limits of the `Order file:` value
  check.
- `review record` of a structure verdict: when the ledger step fails after the verdict file was copied, and when the
  file left behind refuses the next `--from-file`, the message gives the way that records (checked by a test that
  follows it): fix the cause, remove the file with no ledger row, run the same record command again with the same
  `--from-file` and `--line2`. A new lane is refused by the Agent gate meanwhile, and no check was loosened.
- Agent gate: an `Order file:` value that holds `-order.md` is judged before the structure gate, the seal and the
  `## dispatch-check` commands (what it must name: the first entry above), so a value that names no order file no
  longer skips them.
- The structure gate's refusal says why the user's way is off when two or more lines of the project layer file name
  user-open; it stays off.
- The seal note counts the files sealed as fixed and says that `--order-amended` takes only text appended under the
  after-dispatch heading and any other change of the order is a `--reseal`; it stays within the 300 characters the
  gate hands on.
- README: a `--reseal` is checked for the two return line heads too; the branch name of the tree branch warning is
  the one order word that reaches the model; limits of the gate's seal check (an order of the same name sealed in
  another area), of the structure review (the reserved `-structure` ending, `rounds:` and `user-open:` read from
  different files in a linked worktree) and of the lane record and its message check.
- Agent gate: a call whose `Order file:` names an order directly in an area folder of records_root that has no
  seal is refused (after the `## dispatch-check` commands, with or without one), so a dispatch whose close would
  fail with `no seal` stops at the dispatch.
- `dispatch order` refuses an order that lists its return file but whose text lacks one of the two closing labels
  the close asks the return for (`KO_LABELS` "decisions" and "better"); the close itself is unchanged.
- `dispatch order` warns (exit code unchanged, after a pass only) when the branch the tree line (`KO_LABELS`
  "tree") names is not a branch item of the write list, since a commit or merge on it before the close fails the
  close; the gate hands this line to the model.
- A seal of an implementation order prints one `order: note:` line with the number of area files sealed as fixed,
  what fails the close after it, and that `close --dry-run` checks the return line heads as soon as the return
  arrives; the gate hands this line to the model.
- `test_runner.py --only <test_x.py> [...]` runs just the named files of `tests/` (a name that is not a
  `tests/test_*.py` file stops the run with exit 2 before anything runs, a repeated name runs once, an `only <k> of
  <n> files` line comes before the summary, and the missing-file check is made against the chosen files); without
  `--only` the run, its output and its exit codes are unchanged.
- Routing rule: an order that commits keeps one closing row that runs, with `--only`, the test files its unit's
  changes touch; the whole suite runs once on the merged tree in the main session, ends before the next order, and a
  failure there reverts the merge.
- Second judgment lane: the second judgment of one unit after implementation now runs by default on a new
  extra-high-effort judge definition instead of the medium-effort one, and a project picks one of the other two
  judge definitions for it in the new `## second-judgment` section of its project rules file (one `lane:` line),
  read with the new entry command `second-judgment`. A bad, unknown or unreadable setting stops the second
  judgment instead of falling back to the default, the user layer does not set it, and the lane of an outside
  review tool is not open yet. The delegation group now holds ten agent definitions; a machine that chose the
  group gets the two new files at the next baseline update.
- Second judgment lane in the Agent gate: a second judgment of one unit (a call of one of the second-judgment
  agent definitions, which now carries one `Verdict file:` line whose review key ends in `-judge`, or a call of any
  type whose `Verdict file:` names a file whose review key ends in `-judge`) whose type is not the project's lane
  is refused, and so is every such call while the lane cannot be read. `review record` records round 1 of a
  `-judge` key only after the gate reserved it for such a call, and takes a `-judge` verdict file under its own key
  only. The final judge keeps its final verdicts under other file names, and the example name of a second review
  lane in `/devenv:cycle` is now `<key>-second-verdict.md`.
- Evidence seal, device number: the end-of-turn compare of the evidence files no longer calls a file replaced (or
  the session folder replaced) because the disk device number changed, which a restart does for the same volume
  and used to report as every transcript replaced. A file counts as replaced only when its inode differs, and its
  bytes are still judged by its size and the hashes of its first and last 4 KiB.
- Closing a stopped lane: `lanes done <lane> --stopped --note "<why>"` (and the same `lane-close: ` line) closes a
  running lane that never returned when this session's main transcript holds a TaskStop of that lane after its last
  prompt, instead of waiting `stale-minutes`. A prompt to the lane after that TaskStop opens it again, a return after
  it is a return to handle, and the next stop shows the note. A plain `done` on a running lane is refused as before.
- Handoff files in the project: in a git repository a new handoff, its history file and its saved results now go
  to the fixed folder `.devenv-handoff/` of the project's main worktree (`sessions/`, `history.md`, `results/`)
  instead of `~/.claude/handoffs/`, and git must ignore that folder (outside a git repository nothing changes: they
  stay under `~/.claude/handoffs/`). `handoff_state.py` prints a `handoff folder:` line; `--carry` and
  `--append-history` write nothing and exit 2 while the folder is refused; the checker fails a handoff file in a
  refused folder with the new code `handoff-folder`; a resume of such a file says
  `continue: no (handoff folder refused: <reason>)`. A resume still finds the files under `~/.claude/handoffs/`,
  which are not moved, and the first history write copies the older history file of the project once so its line
  numbers stay valid. The context stop also finds this session's handoff in the new folder. The run log, the event
  log, the status file and the long-line files stay under `~/.claude/handoffs/.state/`.
  The lean read exemption for the new folder comes in a later unit, so this change is installed together with it.

## [2026.11.24-1] - 2026-11-24

This version holds every change made after 2026.11.14-1, and the four version numbers in between (2026.11.16-1, 2026.11.17-1, 2026.11.20-1 and 2026.11.23-1) were installed on a single machine only and were never published.

### Added
- `/devenv:cross-verify` (run on the user's request only): a Claude reviewer and a codex reviewer judge a design document or a code
  range on their own, answer each other, and agree on one text in stages, each stage writing its own file. The quota
  check runs before every codex call, codex runs read only, and a target is sent only as the skill's send scope says.
  The settings of the two reviewers apply to these two reviewers only.
- `scripts/cross_verify.py resolve`: the model and effort of the two cross-verify reviewers, resolved per field from
  the call, then the user layer's `## cross-verify` section, then the engine defaults; a model given by the call must
  be one of its lane's candidates, and a bad call or user value exits non-zero with nothing on stdout instead of
  falling back to a default.
- Cross-verify reads outside the work folder: the user layer key `codex-reads` of `## cross-verify` lists the files
  outside the work folder the codex reviewer may read (`none`, or 1 to 10 patterns under `~/`; the engine default
  `CODEX_READS_DEFAULT` is the empty list, and the user writes the line by hand). `resolve` knows the key and exits 3
  on a value outside the grammar. `scripts/cross_verify.py` gains `judge_command_text`, which judges one shell
  command text against closed tables of commands, flags, characters per quoting and redirections (only what they name
  is admitted), and `read_allow_patterns`; no command calls them yet.
- The read hook guards the user layer's `## cross-verify` like `## review-rounds`: a Write or Edit that creates,
  changes or removes it, and a Bash command that names the user layer file with `cross-verify` or `codex-reads`, are
  refused (counter `guard` 2). The evidence seal also compares this section, so the first stop after installing this
  version may report `section changed` once for a seal made before it, even though no section was edited.
- Lane check, close lines: where the ledger commands cannot run, a report records a change on a line of its own, `lane-close: ` and the arguments of `done`, `pending`, `add`, `defer` or `drop` (a full agent id for the first two). The Stop hook reads the main text of the turn, runs each line through the checks the commands use, writes the event with `via` `stop-text`, and blocks with the reason when it refuses a line. The table end line is compared with the ledger as it was before the stop wrote.
- Lane check, idle check: the stop blocks the end of a turn while a background run is going, no lane is running and the ledger holds no waiting row, and the block names the ways out (a ledger command or a close line). `lane-idle` in `## project-off` turns only this check off for a repository.
- Cross-verify call runner, answer check: `scripts/cross_verify_run.py call` runs one codex call of a cross-verify stage under a 30 minute deadline that ends the call's whole process group, reads its JSON events and its stderr as two channels, and checks the answer of a clean turn against the table of its stage (not empty, the first and second lines, the counted lines and the limits, and the context: its end line and the numbers of the files it answers); only an answer that passes is completed and written to the output file of the stage. An answer that fails the check, a transient end and an unknown end are called again by the script itself (two retries, after 1 and 5 minutes) within its run time limit; a failure that is not retried (not logged in, a model not accepted, no tool, quota exhausted, the 12 attempts of a name used) ends at once, and every end that is not completed gets a result line and, when the ledger was written, a closing notice line. `start` writes the run-start line and `open` the stage-open line (with a resume line for a stage opened again, and an abandoned line for an attempt whose runner died); `/devenv:cross-verify` now runs `start`, `open` and `call` instead of the tool command itself, and the quota script's own output (its table and its no-quota line) is read for the reset time.
- Premise check, question files: the closing check refuses a question file (a `<order name>-question.md` in the write list) that cites a rules file line without showing it whole and without a line for what it protects and one for what the action touches, judged from the lines the seal read at the order check; the project layer gets a `## premise` section (`rule-files`, add only). Orders sealed before this version are not asked for anything.
- Premise check, the cite notice: the stop shows a notice when the last message of a turn cites a rules file line without showing it whole. It never blocks and works in a session with no lane signal.
- Premise check, question files, follow-up: the refusal for a line the seal could not read gives the reason and a way on, and a byte order mark at the start of a rules file is no longer part of its first line (the first line reads exactly as in the same file without the mark, length, leading spaces and line-ending whitespace included, and a card passes only if it shows that whole line; only the first mark is dropped, a card that carries the dropped mark is refused, and a file that holds only the mark has no first line).
- Handoff checker, accumulated sections (`contract-accumulated`): where this file's `What Did NOT Work` or `Discarded Hypotheses`, or the same section of the previous handoff with items, has a `History:` line, `check_handoff.py` refuses a History path that is not an existing absolute file, an item without a pointer or whose pointer names no valid history line of its kind with its text or that text shortened, an entry count that differs from the items, an item of the previous handoff missing by key, a new item not written in full (a bold title of 1 to 80 characters, a `because:` reason, 1,900 characters or fewer so that its history line stays within 2,000 characters), a `→L<n>` in open work that names a shortened or missing item, and text that is not an item in the previous handoff's section; a pair of files without `History:` lines is judged as before. If handoff_state.py cannot be loaded, the check refuses every file, files of the older format included. `/devenv:handoff` writes the file, runs `handoff_state.py --carry`, then the checker; `/devenv:resume-handoff` briefs a shortened item as its title and `L<n>` and reads that history line as a line range before acting on it.
- Premise check, closing a resealed order: for an order with a question file whose first seal entry holds the cited lines, the close of a reseal reads again the rules file lines its baseline entry holds and lists each one that reads differently now, or cannot be read, as `close: main to sort: resealed: rules line ...` lines for the main session to sort (a byte order mark that an older seal holds at the start of a line is not counted as a difference); the list changes no verdict and no exit code, and a seal edited by hand cannot make this reading end the close with an error, though the question check can still refuse such a seal with exit 6.
- Placed files guard: the read hook refuses, in the main session and in subagents and whether the Agent gate is on or not, a Write, an Edit or a Bash command that writes or removes a file the baseline placed under `~/.claude` (the keys of `files` in `~/.claude/state/devenv-baseline.json` and the bundle's file list) or changes the devenv block of `~/.claude/CLAUDE.md` (counter `guard` 18; a hard link to such a file is refused as guard 9), and the Stop hook of the main session compares those files and the block with the install record and blocks once per turn on a content it does not hold; before, only the baseline state and, while the Agent gate was on, the agent definitions were guarded, so a placed rule, command, script or block could be edited by a session; change a placed file in the plugin's `baseline/files/` and place it with `/devenv:setup`.

### Changed
- `dispatch close --dry-run` runs the closing check without its run, grep0 and files0 rows and writes no state.
- The context Stop hook counts `max-blocks` per fill cycle, not per session: a stop that reads usage under the level
  where the `context N%` notice starts (`warn`) clears the session's block count and its record of the last block, so a
  long session is blocked up to `max-blocks` times again at the next `block` level. The default (2) and range stay.
- The main-session rule parallel-first-main-role.md says that where `## project-off` turns the lane check off for a repository, that repository's own ledger holds the remaining-work table instead of the lane ledger.
- The worker rules (`## worker-rules`) reach a lane started with a `name` of the shape `<task>-<model>-<effort>` as
  well as an unnamed one: the SubagentStart hook looks at the agent definition (`omitClaudeMd: true`; one readable
  definition of the name that sets it is enough), and for a lane name `<task>-<model>-<effort>` at the definition that
  pins that model and effort, instead of at a list of tier names. A definition whose frontmatter cannot be read
  does not withhold the rules from its own type name or from a lane name. The doctor replay `replay-subagent-start`
  now checks that the hook attaches them for a definition it writes under a temporary root.
- Cross-verify: the engine default model of the tool reviewer moves to the tool's newer release (the value is in
  `ENGINE_DEFAULTS` of `scripts/cross_verify.py`; effort `high` as before); a user-layer or project-layer
  `## cross-verify` value and a call argument still take precedence.
- Lane check, close lines, fixes: a close line after a code fence that was opened inside a quote and never closed is refused with a reason instead of being dropped without a word, a line between two backticks of a code span is not read, an error while a skipped line is resolved no longer passes the stop, and a skipped line of an earlier text no longer blocks a new line of the same lane.
- Stop hook output, encoding: the hook writes its output as ASCII-escaped JSON, so a file name that the output encoding cannot write (a name made of bytes that are not UTF-8, or any non-ASCII name under a narrow locale) no longer ends the hook with an error and drops the block it was about to give.
- Hook input and output, encoding: the agent gate, the read guard, the subagent start hook and the return length hook write their decision as ASCII-escaped JSON, and the agent gate, the read guard, the subagent start hook, the prompt hook and the stop hook read their input as UTF-8 where the file system encoding is UTF-8, so a name or text that the output encoding cannot write, or UTF-8 input read under a narrow locale, no longer drops a refusal, a block or an injected rule.
- Handoff checker, `Closed (pointers)`: each listed key must equal the second column of a history line (a line split at ` · `); before, a key passed when ` · <key> · ` stood anywhere in the file, so a key written as several ids joined by ` · ` is now refused.
- Resume read plan, token estimate: `handoff_state.py` now estimates tokens by character class (a Hangul syllable, kana or common symbol 2, any other non-ASCII character 4, two ASCII characters 1, and 2 for each line) instead of counting Hangul, CJK and kana as 1 and four other characters as 1. The old estimate was below the count the reading call reports on measured text (code, tables, path lists, and a 34,964-character line that it estimated at 22,730 while the reading call counted 33,450); the new one is at or above that count on every measured text. The limits (20,000 per range, 25,000 per long line) and the `read plan:` line format are unchanged; token values are larger, so a plan can hold more ranges than before.
- Resume, a refused range: the resume skill's Step 2 now reads a range the reading call refuses as over its size limit in halves (never again whole, and without running the Step 0 script again), and receives a single refused line as a summary from one read-only agent, marked as a summary; the briefing's warnings name each such range or line.
- Cross-verify: the skill no longer sets disable-model-invocation, so the main session may call it when the user
  asks for a council or a cross-verification in their own words; it is never started on the main session's own
  judgment, because every run calls codex (the description and the first paragraph of the skill say so). A target,
  scope or stem that the main chose itself is sent only after the user's yes to the line that shows what is sent.
- Second judgment: the baseline gains an agent definition for the second judgment of one unit. It reads the changed
  diff, the purpose and criteria of the order and the decisions of the user, asks three fixed questions and one of
  the unit, and reports only what breaks on merge (H and M) at medium effort. The routing rule sends the second
  judgment of a unit to it and keeps the maximum-effort judge for final ADR, release-gate, legal, money, permission
  and security verdicts. The delegation group now holds eight agent definitions; a machine that chose the group gets
  the new file at the next baseline update.
- Handoff carry-over: the checker no longer asks a new handoff to carry the `Constraints` and `Changes` entries of
  the previous one or the items of its two accumulated sections (the checks of a new item's form, of pointers, of
  Live items and of the carried goal stay); `--carry` stores the previous items and those `Constraints` and
  `Changes` entries in the history file once and writes only this session's items into the body; and the handoff
  skill writes only what open work depends on.

## [2026.11.14-1] - 2026-11-14

### Changed
- `dispatch close` (second cumulative review fix): the baseline of a resealed order is its last entry `--reseal`
  wrote, an entry without a reason fails, and what differs from the first entry (git status of the trees and of the
  other worktrees included) is listed. A failed close is kept in `<name>.close-fail`, after which the order masks no
  other order's failures until a reseal or its own close (the Stop compare watches the record);
  `close --abandon --reason <text>` gives up a sealed order. A path dirty at the seal and committed as it was is not
  counted again (`pre-seal:` lines), a merged path and what a merge commit holds apart from merging its parents count
  like any path, `--order-amended` lists the appended lines and widened items, a `cannot be checked` line is confirmed by no
  `--sorted` key (the marker keeps the confirmed lines), a failed git command is `cannot be checked`, and a timed
  out row gets SIGTERM before SIGKILL. `dispatch order` writes no seal where git does not ignore improve_root
  (exit 3) and takes a `--reseal` reason on one line only. `records add` refuses a Completed row of a sealed order
  without a closed marker (read in the main worktree) or with an abandoned one, `dispatch audit` and the next order
  list such a row written directly, publish-check P2 reads the configured improve_root, the gate
  takes its warning lines from `dispatch_check.py`, and the gate modules list `review_exempt.py`, `agent_def.py`
  and `rules_layer.py`.
- The order check prints grade warnings. For an order at the implementation stage, `dispatch order` adds `WARNING:`
  lines after its other output and never changes the exit code: W1 grade ① with code that is not a test or with a
  write list of records paths only, W2 grade ① to ③ with two or more gate code paths (the judging modules, hook_return.py and
  hook_context.py included) or a new code path that is a settings file or names a gate, W3 grade ③ or ④ with
  documents only and no rule document, W4 an `Upgrade basis` line whose value is ① or 1 below grade ④ (first token of each value only).
  A test is a path under a tests folder. An error while judging the warnings prints `WARNING: grade warnings skipped (<error class>)`
  and keeps the exit code. Paths under records_root
  are left out; a path the base commit lacks is new. The Agent gate (`hook_agent.py`) hands the `WARNING:` lines of a
  passing order check to the model as PreToolUse `additionalContext` (at most 10 lines of 300 characters; no
  `permissionDecision`), and a refused call carries none.
- The ambiguity line of an order (O3) is read as NFC without zero-width characters and further when its value starts with the yes word (also the other Korean yes word and `yes`): `<yes> · <grade><sep>
  <grade> · <chosen grade>` with two different grades, one parenthesis at most, the chosen grade being the lower of the two and the header grade. The new optional
  raised-by line (O14, a `- ` marker allowed) is `<T1|T2|T3> · <evidence path> · <added label> <value>` and names a
  return or verdict file that exists in the area folder (a link must lead to a file of the folder too); label variants (list marker, `**`,
  full-width colon) are the same line, and a second one fails the order.
- Agent definitions and the lean skill agree on who writes a file. The read-only exploration definition writes no file
  and returns the whole answer within the line limit; the review and adjudication definitions write the `Verdict file:`
  with one Bash heredoc and never run `review record` (the hook refuses it from a subagent); when the hook refuses the heredoc, the verdict goes in the return between `--- verdict ---` and `--- end ---` for the main session to write. Lean rule 2 asks for the
  full text as a file path only from an agent whose definition lists a tool that writes files.
- Lane check fixes from the second dogfood run. A remaining-work table is found by its header only (the table's
  first line, or the line right above a delimiter row), with the state column and the blocker column in two
  different cells, each named by the whole cell or a piece in `()`, `（）`, `[]` or `/`, with spaces, `*`, `_`,
  backticks and a closing `:` dropped: `status`, `blocked by`, `blocked on`, `blocking`, `waiting on`, their Korean
  equivalents and the other built-in names count without a `label-` setting, while a data row or a word inside a
  longer cell does not; a table quoted with `> ` counts. Its block reason adds the way out for a table that is not
  one (rename the column or put it in a code block), and after a lane block the stop judges only the tables and end
  lines written after it, so that way out, a report without the table, or the pasted `lanes table` output clears it
  on the next stop. A `user` question counts only outside a table, a table inside a code block included, so
  the pasted `lanes table` output's evidence cell no longer passes it. A returned lane's block line names
  `pending <agent id> --note "<why>"` next to `done`, as do `check` and the table's verdict cell, and the usage
  text lists `pending` and `watch`. `done` closes a pending lane and a stale lane that never returned, `pending`
  renews a pending lane gone stale, and a pending lane not woken again within `stale-minutes` shows a stop notice
  with commands that run as written. One stop names both table problems (a wrong end line and a hand-written
  remaining-work table) when both hold; a quoted code fence hides a table like a plain one, and zero-width
  characters in a column name are ignored.
  `rules/parallel-first-main-role.md` names `lanes pending`.
- Agent gate: the refusal of a review round past the cap spells out the exemption steps itself (the question dialog
  with the exact label `Run round <N> once`, then the `exempt-record` command with the toplevel, key, round and
  session filled in), since `/devenv:cycle` is user-invoked and no skill the model can call.
- `/devenv:cycle` has a "Lane ledger" section: a role call may run as a background lane, its return is marked with
  `lane_ledger.py done` (or `pending` when the lane will be woken again), and a remaining-work table is the pasted
  `lane_ledger.py table` output; `allowed-tools` lists `lane_ledger.py`.
- Guard judgement fixes from the second cross review. Agent gate: the `fork` and `statusline-setup` exemption covers
  model and effort only, so their review rounds and order checks still run; a call that passes reserves its review
  round in `<improve_root>/state/review-running.tsv` under the ledger's lock, and a second call of the same key is
  refused until that verdict file changes, the round is recorded, or an hour passes; a verdict counts as recorded
  only under its own key; a plugin manifest that is there but cannot be read is a refusal. Review ledgers: no link
  below the repository toplevel is followed, the same bytes under another key are that key's round, counts above
  999999 are refused, and a kept copy is named by a hash of its key. Rules files and the lane check share one fence
  scanner (a fence closes only with its own character and length), and a bad repeated `## context-guard` value takes
  the default its warning names. Lane check: a pipe table without its outer pipes is a table, a question dialog's
  answer and a queued message of the user end a user blocker, a queued task notification starts a turn, a `busy`
  path under `~/.claude` in another case is still refused, a start marker line that does not parse is reported, the
  engine's damage notice may sit between the table and its end line, and loose end lines are scanned without
  backtracking. A lane count file with fields of the wrong kind is damaged. The evidence guard covers the fixed
  entry script, `~/.claude/state/context-guard/`, `~/.claude/state/agent-gate-off/` and the plugin data folder's
  `handback/`, and the return gate's once-only marker names its session and agent.
- Agent definitions are read as YAML for the forms they use (block, quoted, multi-line values, lists, nested
  mappings under other keys); any other form makes the file unreadable, and an unreadable file ranked above the
  match, or any with no match, answers the type with exit 3 instead of "absent". A project or user file whose `name`
  has no `description`, starts with `-`, holds `:` or is over 256 characters is skipped, as Claude Code skips it. An
  install record whose plugin entry is not a list of objects is unreadable (exit 5), not "not installed".
- Agent gate: with CLAUDE_CODE_SUBAGENT_MODEL_FORCE on, a call names `effort` only and a name carries
  CLAUDE_CODE_SUBAGENT_MODEL.
- Review exemptions: an answer is the pair of its session and evidence, picked again under the file lock; a ledger
  whose last line ends in a wide character without a line break no longer breaks `exempt-record` (or
  `review record`).
- `## lane-ledger` holds values the engine reads (`declared-minutes`, `declared-renewals`, `busy-minutes`,
  `stale-minutes`, `max-running`, `shared-files`, `footer`, `hand-footer`, `label-<column>`, `label-<value>`, `off`). The project layer only makes
  them stricter; `off: true` is read from the user layer only.
- `paths`: `improve_root` and `artifacts_root` that are `.git` or `.claude` or inside one warn, and stop `--strict`
  with exit 3.
  Commands that resolve paths in strict mode stop too: `exempt-record` and `exempt-check` exit 3 when
  `improve_root` is there.
- `/devenv:cycle`: a critic or verifier writes its verdict to a file only for the order's `Verdict file: <path>`
  line, the same field the review agent definitions read.
- The fixed entry script takes `--gate`: exit 0 stays 0 and every other exit becomes 2 (the only code a PreToolUse
  hook blocks on) after one `refused` line. The README's "Calling the Engine from Hooks" sets the caller rules:
  pass codes per command, exit 4 always a block in a gate, and a Stop hook that passes and shows a missing engine.
- The settings guard of the user layer (`## context-guard`, `## lane-ledger`, `## project-off`, `## dispatch-check`
  and `## review-rounds`) judges a Bash command only when it names the user layer file (`~/.claude/…`,
  `$HOME/.claude/…`, its absolute path, or a relative name from `~/.claude`); a project's own
  `.claude/devenv.local.md` can be written with any words.
- The evidence guard covers the review round ledger (`review-rounds.tsv`) and its kept copies (`review-archive/`)
  the way it covers the exemption file, and a subagent may run `review status` but not `review record`. The user
  layer's `## dispatch-check` and `## review-rounds` are guarded like `## project-off`. The doctor line `replay-read`
  checks both.
- The After Handoff, Before Handoff and Reviews gates do not judge a session with two or more transcript copies under
  `~/.claude/projects/`: they print `WARNING: after-handoff messages not checked: more than one transcript for the
  session` (and the reviews line), and `continue:` does not change. The exemption check counts copies the same way.
- `rules/parallel-first-main-role.md`: one row of the remaining-work table is one dispatch; waiting rows go into the
  lane ledger with `lanes add` and the table is the `lanes table` output; a waiting row names its blocker with one of
  five kinds of evidence (the running lane, the files shared with it, the user question, the concurrency cap, or an
  outside reason stated in a sentence); the main session being busy is not a blocker. The rule names what the Stop
  hook enforces and what it does not check.
- The review and adjudication tier definitions: when the order has a `Verdict file: <path>` line (only that
  field; a path elsewhere in the order does not count), the whole verdict
  (line 1, line 2, the verdict line for the judge, every finding with its evidence, then every section the order
  asks for) goes into that file with Bash, and the return holds only those first lines and the path.
- `/devenv:setup` installs what the engine relies on without a question (the three link commands,
  `rules/context-stop-handoff.md`, the fixed entry script, and `devenv.local.md` when missing) and asks four
  choices first, each with a recommendation and its reason: the delegation group (the seven tier agent
  definitions, the routing and main-session-scope rules, and three block items that follow the group), the
  main-session group (the parallel-first and user-input-visibility rules), the CLAUDE.md block by section, and
  the cross critic (the quota check script is placed only with Codex). Existing files and overlapping lines are
  asked about only when there are any; the other settings keep their defaults and setup names their sections.
- `scripts/baseline_sync.py`: a manifest line may end in `[<group>]` and a block item may carry
  `requires: <group>`; `--groups a,b` (or `none`) and `--sections "<title>,..."` choose them, and the chosen
  groups are stored and reused, the SessionStart step included. A file of a group that is not chosen is never
  written and one placed earlier is left in place (`unchosen`, a new summary count). A group the bundle adds is
  never chosen automatically (`new-groups`, the SessionStart line and the doctor point at `/devenv:setup`). A
  consented state with no `groups` key is not read as no group: updates write nothing until setup chooses them.
- The block items drop three personal policy lines (no AI attribution trailer, the self-learning log, the
  progress report format); they move to `baseline-candidates/claude-md-candidates.md`. The block offers 49
  items in 10 sections.
- `/devenv:lean`: what the user must be told (items that need the user's input, answers to the user's
  questions, the progress table the user's rules require) is never capped; a progress question asks for the
  table; report lines read `lane · result · next · expected completion`, with
  `expected completion: unknown (no measured duration yet)` when no measured duration exists.

### Added
- `scripts/test_runner.py` runs every `tests/test_*.py` of a root (`--root`) as its own `nice` 10 process, 2 at a
  time by default (`--jobs N`, `--serial`), with a time limit per file (`--timeout`, default 600 s; a timed-out file
  and everything it started are killed; what a file leaves running when it ends gets SIGTERM, then SIGKILL after one
  second). It writes one log line per file (anew on every run) and the full output of each file beside the log, and
  prints one summary line with a `skipped` count for files whose every test was skipped; it exits 1 on a failed or
  timed-out file, a file that ran no test, or when the file names in the log differ from the names found after the
  run. `test_*.py` in sub-folders of `tests/` are listed on stderr, not run. SIGINT, SIGTERM and SIGHUP stop the
  running files.
- `scripts/records_move.py` (`check`, `apply`) moves the records of a linked worktree under an ignored
  `records_root` into the main worktree after its branch is merged with `--no-ff`, and leaves them behind otherwise
  (a fast-forward, squash, cherry-pick, rebase onto the main branch, a branch with no commits of its own in the
  merge by its reflogs, or a detached HEAD is exit 6; `commit`, `revert`, a `cherry-pick` that is not a
  fast-forward, and `rebase` or `pull --rebase` picks count as its own commits). It copies new files without
  overwriting and does not bring back a moved file the main worktree removed, appends missing registry rows, numbers
  `TD-NEW` lines above `## Resolved`, records each copy in `<improve_root>/state/records-move.tsv`, writes under the
  `records.py` lock through temporary files, and writes nothing on a conflict (exit 5), including a TD number the
  main file holds with another text. It skips `.DS_Store` and temporary files, and stops with exit 3 when
  `records_root` is ignored only in part or not in the worktree's branch. The README section "Moving Records When a
  Worktree Is Merged" gives the merge steps.
- Work after a handoff: the baseline `/handoff` input (below) starts a window in which returns, dispatches (Agent, Workflow,
  SendMessage), writes (Write, Edit, git calls that change state), background runners and schedules are counted;
  the handoff procedure's own calls are not. Each must be named by the name value `<name> (<id>)` of a Live item
  (a lane's first return, also by a `Closed (pointers)` key; a dispatch; a runner), a `Live scheduled` name equal
  to its key (a schedule), or a line `- <kind> <key> → <what came of it>` in the new optional section `## Work After Handoff`,
  never by file times or a Live item's after-return. A teammate's plain-text message is not a return. The writing side fails with `after-handoff-work`; a resume prints
  `WARNING: N work item(s) after the last /handoff are not in the handoff file` and
  `continue: no (unrecorded work after handoff)`, after the other three reasons, or
  `WARNING: after-handoff work not checked: <reason>`. A handoff written before this change has no such section,
  so resuming it can stop once.
  The baseline is the last `/handoff` input that a whole write of the handoff file follows (a Write, a `>`
  redirect or `tee` without `-a`, by the session or by a lane it dispatched, even one that writes other files);
  an Edit, an append (`>>`, `tee -a`), a refused write or a Write with no result does not move it. Without one, it is the input before the
  first call that names the file's full path (the checker run counts); without that either, the last input, with
  `WARNING: after-handoff work: baseline not confirmed, last /handoff input used` when there were two or more (a
  typed `/handoff` line and the Skill call right after it are one input, and its arguments stay with it). So
  a later `/handoff` that ended before writing the file does not empty the window, and the message gates
  (`after-handoff`, `before-handoff`, the resume's message lines) take the same baseline. When a Live
  item and a call both carry an id, only the id matches (a new lane under an old name is counted). A writer lane
  writes the handoff file (full path), makes no other write but the procedure's own (under this home's
  `~/.claude/handoffs/`, a path with a `tmp` component, a handoff script's output) and changes no git state; the home
  counts by its link-resolved path too, and a lane's records are read from every session folder of the project. A
  redirect is read before quotes are removed. An Agent call whose result is a refusal is not counted. A Bash call is read per simple command: shell
  keywords and wrappers (`env`, `timeout`, `nice`, `nohup`, `sudo`) are skipped, `bash -c` strings are read again,
  and only the command that runs a handoff script is left out. Backticks are ignored on both sides of a `## Work After Handoff` key. A lane that returned
  before the baseline is past its first return: a later notice with the same body is that return again, another
  body is a new return. The resume shows a lane as `<name> (<id>)`, prints a not-checked
  reason once when messages and work share it, and `--after-all` (anywhere with `--resume`; without it, a usage
  error) lists every line instead of `… and N more`.
- `lanes pending <lane> --note <why>` marks a return that is not the end (the lane will be woken again); until it
  returns again it holds blockers like a running lane. A remaining-work table (state and blocker columns) without the
  ledger's end line blocks even in a session that never started a subagent.
- The evidence guard refuses a link (`ln`, hard or symbolic) to a guarded file and a write through an existing hard
  link to one. A damaged ledger line, unreadable start markers and an unreadable block count are shown, not skipped.
- `lanes watch [--timeout-min N]` waits for a background lane of the session to return (exit 7 on timeout). A lane
  whose meta has no `finished` key is judged from its transcript (`end_turn` after the last prompt), and a lane the
  session's ledger names by agent id is read from the project's other session folders too.
- The evidence guard refuses changes to the plugin install record (`~/.claude/plugins/installed_plugins.json`) and the
  installed plugin code (`~/.claude/plugins/cache/`), and permission or attribute changes (`chmod`, `chown`,
  `chflags`, `xattr`, `setfacl`, ...) and `mkdir` on the guarded paths.
- `## lane-ledger` `hand-footer: <phrase>` (both layers add) and `label-<value>` for the table's state and verdict
  values. The end line carries `rows R`, reads `?` or `N+` for rows without an eta, and a loose end line counts only
  right under a table.
- Doctor line `dispatch-check`: the order check commands of both layers on one line; WARN for one that cannot be
  split into a program and its arguments.
- `/devenv:cycle` records each verdict with `review_rounds.py record` before the next review of its file; its
  `naming`, `review-rounds` and `dispatch-check` rows name what the Agent gate reads.
- Agent gate, name rule: a `name` on a type whose definition does not pin both `model` and `effort` is refused,
  and so is a name that is not `<task>-<model>-<effort>` (at most 64 characters) or whose tokens are not the pinned
  values. `rules/subagent-model-routing.md` says the same.
- Agent gate: a `fork` call without the prompt line `FORK_REASON: conversation-context` is refused. A definition
  key `devenv-requires-line: <label>` asks for one prompt line `<label>: <number>`; the bundle's upgrade tier sets
  it with `Upgrade basis`, the line its routing rule asks for.
- Review round ledger `scripts/review_rounds.py`, run as `~/.claude/scripts/devenv_engine.py review record|status`
  (the fixed entry script's closed list gains `review`): one row per verdict in
  `<improve_root>/state/review-rounds.tsv`, counts from the verdict's second line, idempotent by sha256, a kept
  copy per round. The Agent gate refuses a call with a `Verdict file:` line while that verdict is unrecorded, and a
  round past `rounds:` of `## review-rounds` (user layer; the project layer only lowers it) unless `exempt-check
  --require-key-in-question` exempts that round.
- `## dispatch-check` takes `command:` lines: on a call with one `Order file: <absolute path>` prompt line the
  Agent gate runs every layer's commands with the order path as the last argument and refuses on any other exit
  than 0, on a command that cannot run, and when they have not ended 300 seconds after the hook started (the hook is
  registered with `timeout: 360`; a PreToolUse hook that times out lets the call through). Outside a git
  repository review rounds are not counted: the call passes that rule with one notice.
- Agent gate with `## project-off`: the first skipped call of a session shows one notice that the gate is off in
  that repository; without a session id or a writable marker it shows on every call.
- Lane ledger `scripts/lane_ledger.py`, run as `~/.claude/scripts/devenv_engine.py lanes add|defer|done|drop|baseline|table|check`
  (the fixed entry script's closed list gains `lanes`). A waiting row names one or more blockers (`lane`, `files`,
  `user`, `busy`, `declared`, `capacity`, `none`) whose evidence the engine checks; `add` and `defer` write only when one holds,
  and a name with `→`, `->` or `=>` is refused. Running and returned lanes come from the session folder, one table
  row per agent id. The ledger is `~/.claude/state/lanes/<project folder>-<hash>.jsonl`, shared by the worktrees of
  a repository; each line carries its session.
- `table` prints the remaining-work table with the end line `remaining N min · done by HH:MM · rows R · ledger <hash>`
  (the words `rows` and `ledger` take labels too). The hash mixes the session id and this session's ledger lines, and
  the stop blocks a table whose rows above the end line differ from `rows R` (a row added by hand).
- The Stop hook `hook_context.py` runs a lane check after the context check: it blocks the end of a turn while a
  waiting row has no holding blocker, a background lane returned after its last `lanes done`, or the turn's latest
  table end line lacks the current hash. At most three blocks per turn, counted from the transcript's last turn start;
  the fourth stop passes with `lane check blocked 3 times this turn; unresolved: <names>`. The context block always
  comes first, and a context notice and a lane block go out as one answer.
- The SubagentStart hook leaves one marker line per started subagent under `~/.claude/state/lanes/started/`; a lane
  whose meta file does not appear within two minutes is reported as `lane check could not judge` and never blocks.
- The evidence guard refuses changes to `~/.claude/state/lanes/` and to subagent meta files (`agent-<id>.meta.json`),
  lane ledger changes from a subagent (a call with `agent_id`), and changes to the user layer's `## lane-ledger`
  section.
- `/devenv:doctor`: the `lane-ledger` line, lane cases in `replay-context` (a holding row passes, a row without a
  blocker and a hand-written table end line block) and in `replay-read` (ledger writes refused, the `lanes`
  command passes, a subagent change refused).
- `capacity` blocker: it holds while the running background lanes reach `max-running` (default 10). At a stop
  they are the stop input's `background_tasks` entries with status running; `add`, `table` and `check` have no
  stop input and count the session folder's running lanes. The project layer can only raise `max-running`.
- `## project-off` in the user layer: `<main worktree absolute path>: agent-gate, lane-check` turns the Agent gate
  or the Stop hook's lane check off for that repository (its linked worktrees and subfolders included). Read from
  the user layer only; a project file's section is not applied. The evidence guard refuses changes to it, the
  session start names the devices that are off, and the doctor line `project-off` lists the repositories (WARN for
  the current one). The evidence guard itself can never be listed.
- Agent gate `scripts/hook_agent.py` (PreToolUse on Agent and Task), active where the delegation group of the
  baseline is installed: a subagent call without `model` or `effort` is refused (statusline-setup and fork are
  exempt), and so is one whose values differ from what its definition pins (resolved as `agent-def` does). A call
  it cannot judge is refused with a reason naming what broke; only a missing state file lets it through
  unjudged. Type names, the plugin prefix and the
  exempt types are compared without surrounding space and case, as Claude Code resolves them. A definition that hides
  one the baseline placed is judged on the placed pins with a warning, and a malformed state is a refusal instead
  of turning the gate off. The doctor line `replay-agent` replays it,
  and `rules/subagent-model-routing.md` names it as the enforcement.
- Evidence guard in `hook_read.py`, lean mode on or off and in subagents: a Write or Edit of a session transcript
  (`.jsonl` under `~/.claude/projects/`) or of the review exemption file is refused, and so is a Bash command that
  writes to them (a redirection, tee, sed -i, cp or mv onto them, rm, truncate, find -delete, or a script that
  names them with a write call). Paths are folded (`//`, `/./`), a Write or Edit is judged on the real path, `mv`
  counts at either end, and a `.claude/projects` folder under another home passes. Reading passes, and
  `exempt-record` passes. The doctor replay checks both. A `find` is judged by its -delete, -exec, -execdir,
  -ok and -okdir actions; a judgement that fails refuses a call that names a guarded place (the user's
  `~/.claude`, not a project's own `.claude/`).
  It also refuses writes through `bash -c` and `uv run`, `perl -i`, `tar -C`, `unzip -d`, `curl -o`, `wget -O`,
  `ditto`, `touch`, `git -C`, removing or moving a folder above the guarded files, and changes to the baseline
  state and the placed agent definitions the Agent gate reads; inline scripts and heredocs are judged on their own
  text.
- `scripts/agent_def.py`, run by the fixed entry script as `agent-def <type>... [--cwd DIR]` or `agent-def --all`:
  the definition file a subagent type resolves to (project `.claude/agents/` folders from the working folder up to
  the git toplevel, then `~/.claude/agents/`, then a `<plugin>:<name>` in the plugin's install path), with its
  model, effort, tools and omitClaudeMd and the definitions it hides, as one JSON line per type. Exit 0 found,
  1 not found, 2 usage, 3 unreadable frontmatter, 5 install record unreadable or ambiguous. A project or user file
  with no frontmatter or no `name` is skipped as documentation, and a YAML comment after a value is dropped.
- Review round exemptions: `scripts/review_exempt.py record` keeps the user's approval of one review round past
  `review-rounds` as one row (key, round, the answer as a JSON string, session id, UTC time) in
  `<improve_root>/state/review-exemptions.tsv`, read through `paths` in strict mode from the main worktree.
  `check` exempts the round only when exactly one row has that key and round. `--verify-transcript` looks for the
  answer among the user's messages in the session transcript. Exit codes 0, 1, 2, 3, 5, 6 and 7. The fixed entry
  script runs them as `exempt-record` and `exempt-check`, and `/devenv:cycle` asks the user before writing a row.
  `--require-key-in-question` accepts only an answer in a question dialog whose question text names the key as a
  whole word and `round <N>`. The yes is the engine's fixed accept label `Run round <N> once`: with a transcript
  check `--quote` must be exactly that label and the answer must equal it whole, a row keeps the matched record's
  uuid as its evidence, one record backs one row, and `--home` is refused together with a transcript check. Two or
  more copies of the session's transcript under `~/.claude/projects/` close the check (exit 7).
  A transcript check runs only when HOME is the account's own home, rows written without one are never backed
  by one, and a key character next to the key in the question makes another key.
- The seven tier agent definitions of the baseline set `omitClaudeMd: true`, so those subagents load no CLAUDE.md
  and no user rules files, and carry a `## Worker rules` section with the rules their role needs. The routing
  and main-session-scope rules say that an order states every project fact the task needs.
- SubagentStart hook `scripts/hook_subagent_start.py`: the `## worker-rules` sections of the user and project
  `devenv.local.md` (user first) are added to a baseline tier subagent before its first prompt, up to 4000
  characters; over that nothing is added and the doctor line `worker-rules` warns.
- `/devenv:setup` brings CLAUDE.md up to date: after the block items are chosen, the lines outside the block that
  say the same as a chosen item are shown as one table and removed when the user says so
  (`baseline_sync.py --outside-lines` lists `N:HASH<TAB>text`). Files of the same name that already exist are
  asked about once, with all to the bundle version as the recommended answer (`--take-all`).
- `/devenv:setup` and `scripts/baseline_sync.py` place the baseline bundle under `~/.claude` after the user's
  consent: five rules files, seven agent definitions, three link commands, and the user rules file. A dry-run
  comes first. A file the user changed, or one that existed without a record, is a conflict and is overwritten
  only when the user takes it. Every overwrite is copied first to `~/.claude/backups/devenv-baseline/<UTC time>/`.
- A `CLAUDE.md` block between the `DEVENV:START` and `DEVENV:END` markers. It holds only the items the user
  chooses in `/devenv:setup` (52 items in 11 sections), grouped under their section titles, and is replaced whole
  on every write; lines edited by hand inside it are overwritten after a backup. The choice is stored and
  reused; an item that leaves the bundle is dropped with one line, and a new item is never chosen
  automatically. With no item chosen, `CLAUDE.md` is not opened. Lines outside the block change only when the
  user picks them (`--drop N:HASH`).
- The SessionStart hook applies the conflict-free part of a new baseline version once the user has consented,
  and names it in one line. With an open conflict it writes nothing and points at `/devenv:setup`.
- The doctor line `baseline-drift`, and the user rules file section `## baseline-skip`.
- A placed file the user deletes is reported as `user-removed` and is not placed again until the user takes it.
  The SessionStart line is also shown to the user and names the files it wrote. Read-only and hard-linked
  targets are refused. `--apply` on an empty bundle records no consent. `## baseline-skip` accepts `*` items,
  indented items, `./` and `~/.claude/` prefixes, backticks and trailing comments, and warns about headings and
  lines it cannot read.
- The context stop hook blocks before Claude Code's auto-compaction: at the set `block` (94% by default) or 2 points
  before the compaction point (window minus 33,000 tokens, narrowed by `autoCompactWindow` in
  `~/.claude/settings.json`), whichever is lower, so 81% on a 200,000-token window. Provider-prefixed model ids
  and opus and sonnet from 4.6 on get their 1,000,000-token window. A handoff after a block lets later stops
  pass only until usage rises 5 points. A context-guard key given twice warns.
- When `settings.json` cannot be read or its `autoCompactWindow` is not understood, the context stop hook keeps
  the block before the window's own compaction point (fail-safe) instead of the set level. It reads `auto`,
  integers, integral floats and the shorthands `500k`, `1m` and `200`.
- The SubagentStart worker rules are marked by layer, user first and taking precedence, after a line that puts the
  order and the agent definition first; `project: off` in the user layer's section drops the project layer. The
  delayed transcript read joins text blocks with a newline. The doctor line `context-guard` also checks the
  per-model `autoCompactWindow` values. The tier definitions say one thing about background work: watch a
  detached command to its end before returning.
- The doctor replays every registered hook: `replay-context` (Stop), `replay-prompt` (UserPromptSubmit) and
  `replay-subagent-start` (SubagentStart) join the five earlier replays. `--take` and `--take-all` together are
  a usage error.
- `rules_layer.py paths` takes `--strict` (a problem in the asked range exits 2 with one stderr line and no
  path), `--main-worktree` (paths under the main worktree from a linked one) and `--home <dir>` (the user layer's
  home, for tests).
- The doctor line `rules-sections` warns when the older user file `~/.claude/handoff-rules.local.md` holds a
  section only `devenv.local.md` applies (`worker-rules`, `paths` and the other later sections).
- The baseline rule `parallel-first-main-role.md` gains a `## Work order` section: request order by default,
  the work to solve first when requests are related (dependency, conflict, same cause), waiting work skipped,
  running work never interrupted, a reason line when the order changes.
- `## priority` (user or project layer; the project layer's section wins whole): work order classes, highest
  first, read by `rules_layer.py priority`, added to the session context by the SessionStart hook, and shown
  by the doctor line `priority`.
- `rules_layer.py paths` for gate tools: `--strict` exits 3 (no longer 2, which stays the usage error) and also
  stops on `## paths` in the older file name and on overlapping `improve_root` and `artifacts_root`;
  `--require` needs each listed key set by a layer; `--json` gives everything in one call; `--relative` prints
  root-relative values; `--main-worktree` also takes the main worktree's project file; outside git the
  `toplevel:` line says so.
- The baseline places `~/.claude/scripts/devenv_engine.py`, a fixed entry for project hooks and gate tools: it
  finds the engine in `installed_plugins.json`, runs a command from a closed list with the same Python, and
  exits 4 when the engine is not found. `baseline-drift` now also warns about placed files older than the bundle
  at the same version.
- `~/.claude/devenv.local.md` is placed only when missing and is never tracked or a conflict (`kept-user-file`).
  `baseline-candidates/claude-md-candidates.md` points at the block items and quotes no user line. An item with a
  tab-indented line below it is kept by `--drop`.
- A Write, Edit or Bash call that would change the `## context-guard` section of `~/.claude/devenv.local.md` is
  refused, with lean mode on or off; the user edits that section by hand.
- The context stop hook waits up to 2 s for the turn's last assistant record (Claude Code 2.1.321 calls Stop
  before writing it), matching Stop's `last_assistant_message`; when it never comes, the hook judges on what it
  read and says `transcript stale` on stderr.
- `baseline-candidates/`: candidates kept for review. No script reads them.
- The Stop hook `scripts/hook_context.py`, whether lean mode is on or off: from the `warn` level (70% of the
  context window) it shows the user `context N%` once per 10% step; from the `block` level (94%) it blocks the
  end of the turn and asks for `/devenv:handoff`, at most `max-blocks` (2) times per session. The levels,
  `window` and `off` come from `## context-guard` in `~/.claude/devenv.local.md` (user layer only; a project
  file's section is not applied). The doctor line `context-guard` checks the registration and the values.
  `rules/context-stop-handoff.md` now names this hook instead of another plugin's.
- The UserPromptSubmit hook `scripts/hook_prompt.py`, while lean mode is on: a full-answer keyword in the user's
  message (`full report`, `full answer`, `status table`, four Korean ones, and `- <keyword>` lines of
  `## lean-full-keywords` in the user layer) adds a note that lifts the line cap for the turn and asks for the
  full table of remaining work; a question (a final `?`, or a word for progress, status or remaining work)
  adds a note that the answer has no line cap. `/devenv:lean` rule 1 describes both notes.
- The rules section `## paths` (user and project layer): the engine keys `improve_root` (default `.improve`) and
  `artifacts_root` (default `scratch`), plus any key a layer writes for a file the project decides on (a ledger,
  a backlog), each a path relative to the project toplevel. A bad key name or value warns; a bad value keeps the
  value from the layer below. `scripts/rules_layer.py paths <dir> [--key <key>]` prints the resolved
  absolute paths, so project tools and hook lines share one resolver.
- The doctor lines `work-paths` (bad `## paths` values; an `improve_root` folder git does not ignore) and
  `project-hook-scripts` (a script path in a project hook command that does not exist).
- Cross critic: `/devenv:setup` Step 6 and the `/devenv:cycle` section "External critic" ask the user once which
  second reviewer runs next to the critic lane: `codex` with a model, an effort and a Claude fallback (or none),
  `claude` with a model and an effort, or `none`. `scripts/cross_critic.py` stores the answer in
  `## cross-critic` of `~/.claude/devenv.local.md` (`get`, `set`, `detect`, `check`). Nothing is defaulted: with
  no valid section, `get` prints `unset: ask the user` or `invalid: <reason>; ask the user` and exits 3.
- The baseline places `~/.claude/scripts/codex_quota.py`, moved from `baseline-candidates/`. Its exit codes are
  unchanged: 0 when a Codex call is possible, 2 otherwise (fail-closed). Messages are English, `--json` masks
  the same account keys as `--save`, reset times use the local time zone with its UTC offset, and an
  unexpected response shape or a failed save exits 2 instead of ending in a traceback.

### Fixed
- The subagent guards of `hook_read.py` (lane changes, review records, order seal and close) skip redirections
  wherever they stand (`2>&1`, `>/dev/null`, `>| f`, `<<< x`, `3<&0`, `&>f`), so a redirection between the entry
  script and its command no longer opens them, and a word built at run time in the entry's command place is refused.
  A quoted-word heredoc that `cat` or `tee` takes is data in any command (backticks and script names in a verdict
  body no longer refuse it), unless the body names a guarded place; a heredoc a shell or python takes is judged as
  before. A subagent command that names an engine script, the seal or state folder or a verdict file passes only in
  a closed list of forms (reads, test runs, engine reads, a review lane's verdict heredoc; guard 14), and an
  implementation tier's Write or Edit of a records-area verdict file is refused (guard 16). A subagent call is
  judged within 5 seconds and one
  the guard cannot judge (an error, the time limit, input it cannot read) is refused (guard 17); the order check's
  standard input pattern and the brace expansion no longer take seconds on a long command.
- The Agent gate hands only the engine's grade lines (W1 to W4 as `dispatch order` prints them, and the `skipped`
  line with an error class) to the model; any other output line, with a control or format character or not, is not
  handed on, and a refusal's reason leaves out a line with a control or format character. The same order check in
  both layers (entry or module form) runs once, the user layer's.
- `test_runner.py --log` refuses (exit 2) a path that is not this runner's log and leaves it and its `.d` folder as
  they are. The mechanical-edit tier asks for the `Order file:` line like the two upper tiers, and `agent_def.py` reads
  `devenv-requires-order-line` as a value. The routing rule says the entry script runs as `<python>
  ~/.claude/scripts/devenv_engine.py …` and that a commit or merge order runs the whole suite with `test_runner.py`.
- A file the hooks read or append to that is not a regular file (a FIFO, device, socket or folder, or a link to
  one) is no longer opened, so the hook does not hang on it: the rules layer files, the user layer in a Write or
  Edit, the evidence seal and its `.pruned` markers, `~/.claude/settings.json`, the lean state file, the baseline
  state file, the context stop hook's state files, the transcript tail the context stop hook and the lane check
  read, the handoff heads, the lane ledger with its markers and lane meta files, and `events.jsonl`. Each takes
  its reader's existing error path: a rules file warns `rules file unreadable`, the user layer guard reads no
  text, a seal of this kind is damaged and blocks the stop with `seal lost` (never the notice of a missing seal),
  another session's `.pruned` marker of this kind leaves that old seal for the next prune, the lean state is
  unknown, the Agent gate cannot judge the call, and the event is not recorded while the hook's decision is still
  printed. A folder in such a place is reported as before (`IsADirectoryError`). The opened file is checked
  again, so a file swapped for a FIFO after the check is refused too; the lean state file and the review round
  ledgers still read by path.
- The evidence guard refuses `mkfifo` and `mknod` on a guarded path, like `touch`.
- `git check-ignore` (init-project, doctor) gives up after 10 seconds, so a `.gitignore` that is a FIFO reports the
  ignore state as unknown instead of holding the command.

### Removed
- Baseline no longer installs the `handoff` and `resume-handoff` command wrappers into `~/.claude/commands/`; use the plugin skills `devenv:handoff` and `devenv:resume-handoff` (the `lean` wrapper stays). Sync does not delete a `~/.claude/commands/handoff.md` or `resume-handoff.md` that is already installed, so delete them by hand.

## [2026.11.10-5] - 2026-11-10

### Changed
- The skills are English only. The handoff markers are English: `→ decision:` (`unchanged` when nothing
  changed) in After Handoff, `→ reflected: <section title>` or `→ unrelated` in Before Handoff, `(independent)`
  in Exact Next Step, and `<adopted/rejected>` in the checker's Reviews placeholder. The checker prints the
  English markers in its failure lines.
- The rest of the engine is English too: script output (`context_budget.py --table` prints `missing` and
  `total`, `--selfcheck-settings` prints `entries: <n>`, `context_budget_check.py` prints English case names,
  `[REFUSED]`, and `summary:`), docstrings, comments, the README, and the English docs. Korean remains only in
  the Korean docs, the accepted Korean input words, and test data. Exit codes and verdicts do not change.
- The bare continue word `계속` stays a supported continue argument; it is not deprecated. No English bare word
  was added: `continue` would collide with a handoff file selected by a slug that starts with it, so the English
  continue argument stays `--continue` or `--c`.

### Deprecated
- The legacy Korean markers remain accepted, so handoff files written before this release pass and resume as
  before: `결정` (`decision`), `변경 없음` (`unchanged`), `반영` (`reflected`), `무관` (`unrelated`), `독립`
  (`independent`), and `채택/기각` (`adopted/rejected`).

## [2026.11.10-4] - 2026-11-10

### Changed
- `/devenv:lean` with no argument now turns lean mode on for this project, the same as `on`. `session` turns it
  on for this session only, `status` only reports, and `off` still answers with a pointer to `/devenv:lean-off`.
- Both READMEs and the articles show `/devenv:lean` and `/devenv:lean session`; `on session` is still accepted.

## [2026.11.10-3] - 2026-11-10

### Fixed
- A handoff typed under the plugin name (`/devenv:handoff`) now counts as a handoff input, the same as
  `/handoff`, for the After Handoff and Before Handoff checks and its arguments. Another plugin's `<name>:handoff` is not.
- Doctor `settings-names`: a name may hold `@` and `/` (`enabledPlugins.devenv@devenv`), a key that holds a dot
  itself is found (`extraKnownMarketplaces.my.market`), and a list line under `## doctor-settings` that is not one
  name now warns with the count and the first 40 characters of the first such line instead of being dropped.
- Both READMEs and the doctor skill state the `## doctor-settings` line format; the READMEs say to move the
  older rules file's content into `devenv.local.md` and remove the older file when both files exist.

## [2026.11.10-2] - 2026-11-10

First release as the devenv Claude Code plugin. The handoff pair moves into it; entries below this one
describe the earlier standalone handoff commands.

### Added
- Plugin and marketplace in one repository (`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`,
  install id `devenv@devenv`). The userConfig option `python` (required, no default) names the interpreter
  every hook and skill runs; `bin/devenv-py` runs a script with the interpreter given after `--py`.
- Skills: `handoff`, `resume-handoff`, `lean`, `lean-off` (typed by the user only), `cycle` and `doctor`
  (user-invoked only), called as `/devenv:<name>`.
- Hooks (`hooks/hooks.json`), active only where lean mode is on for the project or session: a large Read
  on the main thread is refused (`hook_read.py`), large Bash output is replaced by its head and a saved full
  output (`hook_bash.py`), a subagent return over 30 lines is sent back once (`hook_return.py`, SubagentStop
  and the SubagentHandback tool), and SessionStart records the start load and reminds a lean session
  (`hook_session_start.py`). The model cannot turn lean mode off.
- State files `~/.claude/state/lean-mode.json` (per project key, or per session) and
  `~/.claude/state/devenv-dev.json` (developer mode, off by default), written by `devenv_state.py` only.
- Rule layers: engine defaults, `~/.claude/devenv.local.md`, `<toplevel>/.claude/devenv.local.md`
  (the older name `handoff-rules.local.md` is read when the new one is missing). New sections
  `lean-limits`, `doctor-settings` and 14 cycle override points.
- Doctor: static checks, a replay of every registered hook in a temporary folder, and live firing read from
  `~/.claude/handoffs/.state/events.jsonl` (developer mode only). `dev on|off|status|report` and
  `init-project`.
- `context_budget.py` and `context_budget_check.py` ship with the engine; `handoff_state.py` uses the copy
  next to it first.
- Release test: the top CHANGELOG version, `plugin.json` version and `run_log.VERSION` must be equal.
- `LICENSE` (MIT) and a README in English and Korean.
- An article on the design in English and Korean (`docs/article.md`, `docs/article.ko.md`).

### Changed
- The run log default path is written only while developer mode is on. `HANDOFF_LOG` still wins.
- Skill bodies call scripts as `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/<script> … --py ${user_config.python}`.
- In the `Why` cell of Decisions Made and the why line of an open item, the user's words are quoted and the
  agent's own judgment starts with `agent:`. The checker does not change.

### Removed
- `install.py` and its tests. The plugin is installed with `claude plugin install`.

### Known limits
- Large output of tools whose output format is not documented (an agent listing, for example) is not
  stopped, and a shell redirection that writes the lean state file directly is not refused.
- The release test does not catch a release whose content changed while its version did not.

## [2026.11.10-1] - 2026-11-10

### Added
- Before Handoff gate. The user messages right before the last `/handoff` input (the last 5, counted
  past earlier `/handoff` inputs) and that input's arguments are recorded in a new optional section
  `## Before Handoff`, right before `## After Handoff` (last in the file when there is none). One line
  per message: `- 「<the user's own sentence>」 → reflected: <section title>` or `- 「…」 → unrelated` (written
  with the Korean markers until 2026.11.10-5). `reflected:` must
  name a `## ` section of the file exactly (not Before Handoff or After Handoff). A message that opens
  with a quote of the assistant's output (`'…'`, `「…」`, or `>` lines of 40 characters or more, with 40
  characters or more of text after it) is recorded from the user's own sentence on; copying the quote
  along on one line also passes.
  `check_handoff.py` exits 1 with the new failure code `before-handoff` (one per missing message) and
  prints the lines to copy, only when `CLAUDE_CODE_SESSION_ID` is a UUID.
- Reviews gate. Every review run of the session (an Agent whose `subagent_type`, after its last `:`,
  contains `review`, `critic`, or `judge` or equals `architect` or `verifier`, and every Workflow run)
  needs a row in a new optional section `## Reviews`, right after `## Decisions Made`:
  `- <agent id | runId> · <type> · <final verdict | running> · <adopted or rejected, one line>`.
  A missing row, or a row whose verdict or last cell is empty or a placeholder, fails with the new
  failure code `reviews`; the printed row is not enough as it stands, so it fails until both cells are
  filled. When the transcript cannot be read, `WARNING: reviews not checked: <reason>` follows the
  result block and the exit code does not change. A review launch whose result carries no `agentId`
  (`runId` for a Workflow) prints the same WARNING; the runs that carry one are still checked. Accepted limit: a review done by an agent whose type
  matches none of these words is not counted.
- Resume briefing. `handoff_state.py --resume` prints `before handoff: N user message(s)` with the
  messages (at most 6) after the after-handoff lines and before `handoff age:`, and
  `WARNING: N user message(s) before the last /handoff are not in the handoff file` when
  `## Before Handoff` does not record them all. It is display only: `continue:` does not change. The
  briefing of `/resume-handoff` gets a `BEFORE HANDOFF:` block (after `AFTER HANDOFF:`) and a `REVIEWS:`
  block (after `DECIDED`). The Steps 0-3 call list is unchanged.
- Next-step order. When a numbered step of `## Exact Next Step` is a 🔴 user step, every later numbered
  step ends with `(independent)` (or its Korean marker), `(← n)`, or `(<- n)`; otherwise the new failure code
  `contract-next-step-deps` fires. It is checked on the writing side only, so older files still resume.
- Run log: 7 new integer keys, always present (`null` when there is no value), so a line has 26 keys:
  `after_handoff_lines`, `before_handoff_lines`, `before_unrelated`, `attempt_n` (the try number at one
  handoff file in one session; 1 when the log file does not exist yet), `elapsed_ms` (since the last `/handoff` input), `reviews_found`,
  `reviews_recorded`. In its default mode `handoff_state.py` records the `previous handoff:` path in
  the `handoff` field. A check record's `handoff` is now the absolute path after `expanduser`; a `~user`
  that does not resolve is kept unexpanded instead of dropping the record.
- `run_report.py`: a run that only printed the usage is counted as `handoff_state.py/usage` or
  `check_handoff.py/usage` (and the failure code `usage`); `attempts_by_version` in Check failures gives
  the attempts to pass per version; two new warning kinds, `user messages before the last /handoff not in
  the handoff file` and `reviews not checked`.
- Lean mode line. When `~/.claude/state/lean-mode.json` (the lean skill's state file) exists,
  `handoff_state.py` prints one `lean-mode:` line in both modes: `on (since <UTC time>)`, `off`,
  `off (set for another project)`, or `unknown` (unreadable or malformed; the exit code does not
  change). The mode is project-scoped: `on` counts only when the file's `project` is the current
  project key, `since` is printed only when it is a strict UTC timestamp, and the path is never
  printed. Without the file the stdout is unchanged. The run log gets no new key (26).

### Changed
- Stdout contract exceptions. Without `CLAUDE_CODE_SESSION_ID`, or for a file without `**Session:**`,
  every output is byte-identical to 2026.11.09-3 except these:
  - The module docstring of `check_handoff.py` changes in one place, `(over 16 KiB)` to
    `(over 24 KiB)`, so the usage output differs by exactly one line. It is the only exception to the
    rule that the docstring stays as it is.
  - A failing open item ends with ` (missing: what, why, how)`, naming the lines it lacks, and the
    `contract-live-chain` line reads `Live item <name> from the previous handoff is missing: keep an item
    with id <key> in a Live field, or list <key> in a Closed (pointers) keys list`. Both apply with or
    without the session variable.
  - The size limit is 24 KiB: a file between 16 and 24 KiB no longer prints
    `WARNING: handoff file is <N> KiB`, and a larger one prints `(over 24 KiB)`. The Step 5 size cap
    default is 24 KiB too.
  - The 🔴 check of `contract-next-step-deps` runs on the writing side only.
- After Handoff matching is stricter and shared with Before Handoff. A message that opens with a quote of
  the assistant's output is matched by its own sentence when 40 characters or more of it follow the
  quote, a message of 300 characters or less must be quoted whole, and a longer one is shown and
  matched as its first 259 characters, `…`, and its last 40 (it was the first 300 and `…`). A file written
  with the old matching may need the continue word on resume.
- `run_report.py`: the size statistics count the last direct check of each file directly under
  `~/.claude/handoffs/` (a resume's own check, a fixture, and a scratch path are left out); the limit is
  24 KiB, so the JSON key `over_16_kib` is now `over_24_kib` and the text reads `over 24 KiB`.
- Run log version is `2026.11.10-1`.

### Known limits
- An `unrelated` line is not gated; the briefing shows the original message so a misjudged one can be seen.
- Reviews of earlier sessions are not carried into `## Reviews`; their conclusions belong in
  `Decisions Made` or `Discarded Hypotheses`.

## [2026.11.09-3] - 2026-11-09

### Added
- After-handoff gate. A decision the user gives after `/handoff` starts is recorded in the handoff
  file, and both gates compare against the session transcript. The handoff file has a header line
  `**Session:** <id>` (right after `**Continues:**`; `none` when there is no session id) and an optional
  last section `## After Handoff` with one line per user message:
  `- 「<user message verbatim>」 → decision: <what changed and how>` (`unchanged` is also a line; written with
  the Korean markers until 2026.11.10-5).
  Typed messages, queued messages, and question-dialog answers all count.
- Writing gate: when `CLAUDE_CODE_SESSION_ID` is a UUID, `check_handoff.py` reads this session's
  transcript and exits 1 with the new failure code `after-handoff` for each user message after the
  last `/handoff` that the section does not quote, printing those messages verbatim (at most 5). The
  new failure code `contract-session` fires when `**Session:**` is missing or is not this session's id.
  To check an older file by hand from another session, run
  `env -u CLAUDE_CODE_SESSION_ID python3 ~/.claude/scripts/check_handoff.py <file> --git yes|no`.
- Resume gate: when the file's `**Session:**` is a UUID, `handoff_state.py --resume` prints
  `WARNING: N user message(s) after the last /handoff are not in the handoff file` with one indented
  line per message, and `continue: no (unrecorded messages after handoff)`, even with `--c`. The
  reason order is `project mismatch`, then `newer handoff skipped`, then this one; the WARNING is
  printed whichever wins. The briefing starts with an `AFTER HANDOFF:` block.
- Degrade: when the transcript cannot be judged (missing, unreadable, too large, unknown format, no
  `/handoff` input), both gates print `WARNING: after-handoff messages not checked: <reason>`. Exit
  codes and `continue:` do not change.
- `run_report.py` counts two new warning kinds: `after-handoff messages not checked` and
  `user messages after the last /handoff not in the handoff file`.

### Changed
- Stdout contract exception: in its default mode `handoff_state.py` prints `session id: <uuid>` and
  `transcript: <path | none (not found)>` after the state block when `CLAUDE_CODE_SESSION_ID` is a
  UUID, so the default output is up to 27 lines instead of 25. Without the variable the output is
  byte-identical to before. `/handoff` uses the printed `transcript:` folder for subagent result paths.
- `run_report.py` finds a transcript through `check_handoff.find_transcript`. With more than one copy
  of the session, the most recent copy is chosen; a copy whose status cannot be read is skipped.
- `handoff_state.py --help` documents the two new lines and the resume gate.
- The Steps 0-3 call list of `/resume-handoff` is unchanged.

### Known limits
- A decision that was never typed, or one the session omitted from the file before `/handoff` ran,
  is not caught. The gates compare user messages only.

## [2026.11.09-2] - 2026-11-09

### Added
- Each run-log line has five new keys, always present (`null` when there is no value), so a line has
  19 keys: `session_id` (from `CLAUDE_CODE_SESSION_ID` when it is a UUID, 8-4-4-4-12 hex digits;
  otherwise `null`), `caller` (from `HANDOFF_CALLER`, `handoff_state.py` when it ran the checker),
  `project`, `fail_codes` and `handoff_bytes`. `fail_codes` is set by `check_handoff.py` only: an
  object of fixed failure codes with counts, `{}` on a pass. No other environment variable is read.
  Indented output lines are still dropped and only counted, but a `handoff_state.py` line keeps its
  unindented `live subagent:` and `handoff branch:` lines, which quote Live subagents item names and
  the recorded branch; secret-like values in them are written as `REDACTED`. When `check_handoff.py`
  cannot be loaded, the `handoff_state.py` line is still written but keeps no output line.
- `scripts/run_report.py` summarizes `runs.jsonl` in one command: runs, versions, warnings, check
  failures and attempts until a pass, resume results, handoff size, projects, sessions, and old lines
  without the new keys. Options: `--log` · `--since` · `--project` · `--version` · `--json`. It never
  writes the log and never prints a record's `stdout` or `args`. Exit codes: 0 done, 2 usage error
  (including `HANDOFF_LOG=off` without `--log`), unreadable log, or internal error. `install.py`
  installs it with the other scripts (six files).
- `handoff_state.py` passes `HANDOFF_CALLER=handoff_state.py` to the checker it runs.
- `/handoff` and `/resume-handoff` may run `run_report.py`, but only when the user asks what happened.
  The Steps 0-3 call list of `/resume-handoff` is unchanged.

### Changed
- `check_handoff.py` records the `project` of a checked file from its `**Toplevel:**` header when that
  is an existing absolute folder. Its stdout and its exit codes are unchanged, with one exception: a
  `~user` path that cannot be resolved now ends with exit code 2, where it used to end with a full
  traceback and exit code 1. stderr then shows the last 5 lines of the traceback, followed by one
  `WARNING: run log not written: ...` line.

## [2026.11.09-1] - 2026-11-09

### Added
- `Goal (carried)` has a fifth key, `Constraints`: what was decided not to do and what is out of
  scope. It is copied along the chain like the goal. New items may be added at the end, separated
  by `; `; existing items stay as they are unless a `Changes` entry with a user quote names
  `Constraints:`. `none` means no items.
- `check_handoff.py` fails on provider-specific secret values (GitHub, OpenAI-style `sk-`, Slack,
  AWS, Google API keys, and whole private key blocks). The message names the kind and the line or
  lines, never the value. Replace the token, or the whole key block, with `REDACTED` (no brackets).
- The resume briefing shows `Constraints` verbatim in the GOAL block.
- `README.ko.md` (Korean). `README.md` is now the English default, with a language switch at the
  top of both files.
- This changelog.

### Changed
- When `/resume-handoff` picks a handoff but a file of the same project that is as new or newer was
  passed over, it prints `WARNING: newer handoff skipped (<reason>): <file name>` and
  `continue: no (newer handoff skipped)`, even with `--c`. Reasons: `no usable Exact Next Step`,
  `empty file`, `project unknown`, `not valid UTF-8`.
- The size warning (`WARNING: handoff file is <N> KiB (over 16 KiB)`) now comes after the check
  result and is left out of the resume output. `/handoff` keeps an over-limit file once the
  never-trim list is respected.
- The secret failure block is printed before other failures, so the resume excerpt keeps it.
- `docs/field-map.md` is in English.

### Fixed
- A newer handoff with an empty or placeholder `Exact Next Step` was dropped silently and an older
  file was resumed with `--c`.
- A secret copied into `Goal (carried)` was locked along the chain: masking it counted as a goal
  change. Masked values now compare equal.
- A truncated failure message could print the start of a secret value.
- Adding a fifth `Goal (carried)` key no longer switches the chain comparison off when the previous
  handoff has only four keys.
- A kebab-case name that starts with `sk-` in a path or branch is no longer reported as an API key.
- Masking only the header line of a private key left its body in the file and passed; the whole
  block is now checked and masked.

## [2026.11.08-1] - 2026-11-08

### Added
- First release of `/handoff` and `/resume-handoff` as a canonical, cross-platform repository with
  `install.py` (dry-run by default, `--yes` to apply, backups, rollback, `--python` to choose the
  interpreter written into the command files).
- The continue decision comes only from the resume argument (`--c`, `--continue`, or the Korean continue word).
- Live work is carried in three fields (`Live subagents`, `Live runners`, `Live scheduled`), each item
  with `name (id)`, `does`, `decision`, `result`, `done-when`, `after-return`. The resume script
  judges each subagent from its newest transcript copy.
- `Goal (carried)` is copied verbatim along the `**Continues:**` chain; closed items go to a history
  file and the handoff keeps only a pointer.
- Resume picks only handoffs of the current project (`**Toplevel:**`).
- Rule layers: core, then a user layer, then a project layer limited to four override points.
- Every run appends one JSON line to `~/.claude/handoffs/.state/runs.jsonl`.
