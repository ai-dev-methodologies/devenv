---
name: cross-verify
description: A Claude reviewer and a codex reviewer judge a design document or a code range on their own, answer each other, and agree on one text, stage by stage, with a quota check before every codex call. Use when the user asks for it (council, cross-verify) or types /devenv:cross-verify; never unasked.
argument-hint: "--doc <path> | --range <base>..<tip> [--name <stem>] [--area <area>] [--claude-model M] [--claude-effort E] [--codex-model M] [--codex-effort E]"
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py *)
---

# Cross Verify

A Claude reviewer and a codex reviewer judge the same target on their own, answer each other's findings, and agree on one text of findings, stage by stage. Run this skill only when the user asks for it in their own words (a council, cross-verify, two reviewers who agree) or types /devenv:cross-verify, and never start it on your own judgment, because every run sends the target to codex, an outside tool. The seven stages (S0 to S6) are linked by files in one output folder, so a run that was cut resumes from its files.

## Call and arguments

The arguments of this run are `$ARGUMENTS`. A call with no target is not run: ask the user for one.

| Argument | Meaning |
|---|---|
| `--doc <path>` | A design document; repeatable |
| `--range <base>..<tip>` | A code change: one commit range |
| `--name <stem>` | The front of every file name (the rule is below) |
| `--area <area>` | The folder under the records root; the default is `xverify`, and a session that develops the engine gives `engine` (see Recording the run as an order) |
| `--claude-model` `--claude-effort` `--codex-model` `--codex-effort` | The value of one field of one lane, for this run only (see Settings of the two reviewers) |

- A target is `--doc <path>` (a design document, repeatable) or `--range <base>..<tip>` (a code change), or both.
- The output folder is `<records_root>/<area>/`, where `records_root` is the key of that name in the `## paths` section of the rules files, read as the `paths` command of the rules layer prints it (`rules_layer.py paths <top folder of the work tree> --key records_root`, run through `devenv-py` with `--py ${user_config.python}` like the commands below; the local project file, then the tracked file `.claude/devenv.md` of the main worktree, then the user file), or `.claude/reports` when no layer sets it; create the folder when it is missing.
- The user file is `~/.claude/devenv.local.md`; the project file is `.claude/devenv.local.md` under the top folder of the work tree, or under the main work tree when the session is in a linked work tree and the first one is missing; a `records_root` value that is empty, starts with `/` or `~`, or holds a `..` part is not used and the value of the layer below it stays; a `records_root` that is `.claude` itself, inside `.git` or inside a folder of Claude Code in `.claude` is a problem that the rules layer reports: do not write there, stop and tell the user.
- `--name <stem>` is the front of every file name: lowercase letters, digits and hyphens, never ending in `-order`, `-return` or `-verdict` and never starting with `main-`.
- When `--name` is not given, ask the user for the stem before anything else and never make one up, because the limits and the resume count by stem; a stem the main proposes is shown in the line of the first codex call below and used only after the user's yes.

## Settings of the two reviewers

- These settings apply to the two reviewers of this skill only; the model and the effort of an ordinary delegation (an implementation, a review or an exploration lane) are chosen by the routing rules and never by these settings.

The values are resolved per field in this order: the flag of the call, the `## cross-verify` section of the user layer (`~/.claude/devenv.local.md`), the engine default. The section has four keys, all optional:

```text
## cross-verify
claude-models: <name>, <name>
claude-effort: <low | medium | high | xhigh | max>
codex-models: <name>, <name>
codex-effort: <one lowercase word>
```

- `claude-models` and `codex-models` are the candidate lists of a lane: at most five names, and the first name is the default model.
- `claude-effort` and `codex-effort` are the default efforts of a lane.
- A missing key keeps the engine default; with no section the only candidate of a lane is its engine default.

Resolve the values with the command below:

```text
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify.py resolve [--claude-model <m>] [--claude-effort <e>] [--codex-model <m>] [--codex-effort <e>] --py ${user_config.python}
```

- Pass only the four flags, with the values the user gave or the model and effort the main chose, and never pass `--home`: it replaces the home folder and exists for tests.
- A model flag is accepted only for a candidate of its lane; resolve refuses every other model, and only the user can add a candidate, in the `## cross-verify` section of the user layer, which you never edit.
- The `## cross-verify` section of the project file is never read: the settings of the two reviewers come from the user layer only.
- A model that the main chose among the candidates is passed as a model flag and confirmed by resolve like a model the user named; when no one chose, the model is the one resolve prints.
- Show the user the `model-from` and `effort-from` values of both lanes and every stderr warning line, because a mistyped section title or key falls back to the engine value without any other sign.
- Read only the head of the first stderr line (`refused:`, `invalid:`, `error:`, `usage:`, `devenv-py:` or `WARNING:`) and take no value out of any stderr line.
- Run resolve once without flags to read the base values, then suggest an effort for each lane that has no effort flag.
- The ladder is low, medium, high, xhigh: raise a lane one step, lower it one step, or keep it; at the end of the ladder keep it.
- Raise when the target changes a gate, a hook or a state transition, when its grade is the highest, when the user's words say important, adversarial or break it, when a cumulative diff before a release is judged, or when an earlier run of the same target left an H.
- Lower when the target is a document whose change is wording only. When a raise and a lower both apply, raise.
- Never suggest max; use max only when the user gives it in a flag or in the user layer.
- Suggest no more than high for the codex lane until it is confirmed that the codex tool accepts xhigh; a value the user gives in a flag is sent as given.
- State the chosen values in one line before the first call:

```text
cross-verify effort: claude xhigh -> xhigh, codex medium -> high (base from engine: claude xhigh, codex medium; raised: the target changes a gate)
```

## The output of the resolve command

On exit 0 resolve prints three lines on stdout:

```text
claude model=<M> effort=<E> model-from=<call|user|engine> effort-from=<call|user|engine>
codex model=<M> effort=<E> model-from=<call|user|engine> effort-from=<call|user|engine>
candidates claude=<M1,M2> codex=<M1>
```

The `-from` values say whether a field came from the call, the user layer or the engine. Each kind of input ends as this table says:

| Input | Exit | Lines on stdout | First line on stderr |
|---|---|---|---|
| a valid call, with or without a user section | 0 | 3 | none, or only `WARNING:` lines |
| a call model outside the candidates of its lane, or a call effort outside its grammar | 2 | 0 | `refused:` |
| a wrong command line (no subcommand, an unknown subcommand or flag, `-h`, `--help`) | 2 | 0 | `usage:` |
| a user section with a bad value (an effort or a candidate list) | 3 | 0 | `invalid:` |
| a user file that cannot be read, is not UTF-8, or is a symbolic link | 1 | 0 | `error:` |
| the wrapper fails (a wrong `--py`, or no wrapper found) | 1 or 127 | 0 | `devenv-py:`, or the shell's own message |

- On any exit other than 0 start no lane: show the first stderr line to the user and stop; an exit 127 is the shell's own message that the wrapper was not found.

## What is sent to codex

codex is an outside tool: everything it reads leaves the machine.

- Decide what is sent before the brief is written, never while a stage runs, and write it into the brief.
- By default the files of the review target that are sent are the files that git tracks at the fixed commit (the tip of a code range, otherwise HEAD), and no other file of the project is sent.
- The brief of this run, the stage text of a call and the outputs of its earlier stages, the other lane's verdicts included, are sent as copies when a stage reads them, even when they lie in a folder that git ignores, and nothing else from that folder is sent.
- A target the user named is sent as named; when it lies in a folder that git ignores or is a file of the user layer, tell the user in one line before it is sent.
- Search every file that lies in the work folder of a call, the brief and the stage text included, for the home folder path, the git user name, the git user email and every secret form of the list below, right before the call is made; a file with a hit is not sent, no call is made, and the run stops and tells the user which file and which kind of hit, never the value.
- The secret forms are those of `SECRET_PATTERNS`, `KEY_BEGIN_RE`, `KEY_END_RE` and `KEY_BODY_RE` in `check_handoff.py` of this plugin; this skill is stricter than that check and does not skip a line for the word EXAMPLE:
- a GitHub token: `gh` and one of `p`, `o`, `u`, `s`, `r`, an underscore, and 36 or more letters or digits;
- a GitHub fine-grained token: `github_pat_` and 22 or more letters, digits or underscores;
- an `sk-` API key: `sk-` and 20 or more letters, digits, hyphens or underscores that hold a digit and an upper case letter, with no letter, digit, hyphen or underscore just before it;
- a Slack token: `xox`, one of `b`, `a`, `p`, `r`, `s`, a hyphen, and 10 or more letters, digits or hyphens;
- an AWS access key: `AKIA` and 16 upper case letters or digits;
- a Google API key: `AIza` and 35 letters, digits, hyphens or underscores;
- a private key block: a line of five hyphens, `BEGIN`, capital letters and spaces, `PRIVATE KEY` and five hyphens, with every line up to its `END` line, or up to the last line that is not empty when there is no `END` line; a line of five hyphens, `END`, capital letters and spaces, `PRIVATE KEY` and five hyphens, with the base64 lines just above it; or three base64 lines in a row; a base64 line is a line of 64 or more letters, digits, `+` and `/`, with at most two `=` at its end.
- The target files lie in the work folder under their path relative to the repository root, the output of `git diff` is one target file named `<stem>-diff.patch`, and the list of them is written into section 2 of the brief, so that the number `<k>`, the count of the work folder, the names in the texts and the sent list are one list.
- A text that goes to codex names a file by its path in the work folder and never by a path of this machine.
- The read-only sandbox of codex stops writes and does not stop reads: that codex reads only its work folder is a request of the instruction sentence that the events file of the call can only confirm afterwards.
- Write every file that lies in the work folder of a call, and every file held back, into `<stem>-xv-sent.md` before that call.
- Before the first codex call tell the user in one line what is sent. The user's request is the confirmation of what is sent only when the user named the target (in flags or in their own words); when the main chose the target, the scope or the stem itself, show this line and wait for the user's yes before the first codex call:

```text
sends to codex: <targets> (<k> files, scope: tracked files | named targets only) with <model> · <effort>
```

- When the scope leaves out code that the questions depend on, the agreement is only half of a cross check: say so in the report, mark every codex finding that rests on unread code as (inferred), and offer a new run under a new stem once the user widens the scope.
- Do not count on a message sent to a lane that is already running; decide what a stage needs before it starts, and ask the user between stages.

## Stages and files

Every file is in the output folder and is named after the stem `<stem>`.

| Stage | Lane | Reads | Work folder of the codex call | Writes | Quota check |
|---|---|---|---|---|---|
| S0 brief | the main | the target, the request of the user, the fixed values | none | `<stem>-xv-brief.md` | none |
| S1 first verdicts | a Claude lane and a codex call, both at once | the brief only | `<stem>-xv-brief.md` and the target files | `<stem>-xv-claude-1.md`, `<stem>-xv-codex-1.md` | before the codex call |
| S2 replies | a Claude lane and a codex call, both at once | the brief, its own first verdict, the first verdict of the other lane | `<stem>-xv-brief.md`, `<stem>-xv-claude-1.md`, `<stem>-xv-codex-1.md`, `stage-2.md` and the target files | `<stem>-xv-claude-2.md`, `<stem>-xv-codex-2.md` | before the codex call |
| S3 draft | a codex call | the brief, both first verdicts, both replies | `<stem>-xv-brief.md`, `<stem>-xv-claude-1.md`, `<stem>-xv-codex-1.md`, `<stem>-xv-claude-2.md`, `<stem>-xv-codex-2.md`, `stage-3.md` and the target files | `<stem>-xv-draft.md` | before the codex call |
| S4 agreed text | a Claude lane | the brief, both first verdicts, both replies, the draft | none | `<stem>-xv-agreed.md` | none |
| S5 confirm | a codex call | the brief, the agreed text, both first verdicts, both replies, the draft | `<stem>-xv-brief.md`, `<stem>-xv-agreed.md`, `<stem>-xv-claude-1.md`, `<stem>-xv-codex-1.md`, `<stem>-xv-claude-2.md`, `<stem>-xv-codex-2.md`, `<stem>-xv-draft.md`, `stage-5.md` and the target files | `<stem>-xv-confirm-1.md` | before the codex call |
| S6 rewrite, confirm again | a Claude lane, then a codex call | the brief, the confirmation of S5, the agreed text, both first verdicts, both replies, the draft | `<stem>-xv-brief.md`, `<stem>-xv-confirm-1.md`, `<stem>-xv-agreed.md`, `<stem>-xv-agreed.r2.md`, `<stem>-xv-claude-1.md`, `<stem>-xv-codex-1.md`, `<stem>-xv-claude-2.md`, `<stem>-xv-codex-2.md`, `<stem>-xv-draft.md`, `stage-5.md`, `stage-6.md` and the target files | `<stem>-xv-agreed.r2.md`, `<stem>-xv-confirm-2.md` | before the codex call |

The sent list `<stem>-xv-sent.md` is written by the main, one entry per codex call, and is not the output of a stage.

A codex call also leaves the attempt files of its runner in the output folder, next to the runner's ledger `<stem>-xv-ledger.jsonl`: `<stem>-xv-S<k>-codex-a<n>-events.jsonl`, `-err.log`, `-answer.md` and, after an unknown end, `-tail.txt`.

- S6 runs only when the confirmation of S5 has objections.
- The next stage is the first stage that has no output file of a valid shape.
- Before resuming, compare the fixed values in the brief with the target now and check every existing output file again; when a fixed value differs, do not resume and ask the user for a new stem, and rename a file that is no longer valid and run its stage again.
- A codex call that does not end in `outcome=completed` writes no output file (a file that was there before the call stays as it was): the run stops at that stage with its notice line, and a later run of this skill with the same stem opens that stage again within the limits of the stem, except a stage whose output the main did not accept, which is not opened again.
- This skill never edits the target; applying an agreed change is a separate order with its own review.
- The read list of a codex call is every file that lies in its work folder: the files that the column `Work folder of the codex call` of this table lists for the stage and the files of the review target (the `<k> files` of the sent line); the brief is among them and is also the standard input of the call.
- The read list of a Claude lane is the column `Reads` of this table for its stage.

## Running a lane

### A Claude lane

- The prompt of a Claude lane holds the stage text, an `Output file: <path>` line and the read list with paths.
- Call a Claude lane as a `general-purpose` agent with `model` and `effort` stated and without a name, and keep the agent id the call returns.
- This skill needs no agent definition and no group of the baseline: it runs the same where the baseline was never set up.
- Continue the Claude lane of S1 with SendMessage for S2, S4 and S6, because it already holds the target; start a new lane only when it cannot be continued, with the same model, the same effort and the full read list of the stage.
- Tell each Claude lane to return at most five lines, the path of its output file and the first two lines of that file, unless its write is refused and it returns the whole text of its output between the output lines.
- If a Claude lane is cut by a request limit, call it again with the same model and the same effort and never change the model; when the stage also has a codex lane, run the codex lane first.
- After every Claude lane call read the model and the effort it ran with, from the lane's metadata or its transcript, and compare them with the request; a difference means the stage is not accepted and is reported.
- After every Claude lane call read the tool calls of its transcript: a call that reads, lists or searches a file of this run (a file named `<stem>-xv-` and a name) that is not on the read list of the stage and is not its own output file means the stage is not accepted and is reported; in S1 this is the only sign that the lane did not read the first verdict of the codex call, which is written first.
- A Claude lane writes only the file named on its `Output file:` line; if that write is refused, it returns the whole text between a line `--- output ---` and a line `--- end ---`, and the main copies that text into the file word for word.
- In S1 and S2 start the codex call first, in the background, and then call the Claude lane: that call may block until the lane returns, and the codex call keeps running meanwhile.

### A codex call

1. Run the quota check (see Quota check) right before the call, and call codex only when it exits 0.
2. Build the work folder: copy into it every file of the read list of the stage (see Stages and files and What is sent to codex), write the stage text from S2 on into the output folder as `<stem>-xv-stage-<k>.md` and copy it into the work folder as `stage-<k>.md` (in S6 also the text of S5 as `stage-5.md`), then count the files in the work folder and compare the count with the read list; when the count differs, do not make the call, build the folder again once, and when the count still differs end the run as stopped.
3. Search every file in the work folder as What is sent to codex says, the brief and the stage text included, and write the files of the folder into `<stem>-xv-sent.md`; check that the path of the work folder does not lie under the home folder, because codex tells that path to its model; make no call when a file has a hit or the path lies under the home folder.
4. Run the call with the runner: `start` once for the stem (it writes nothing when the run has started already), then `open` once for this stage in this run of the skill, with every file of the work folder as `--file <name in the work folder>=<absolute path of its source>` (the source of `stage-<k>.md` is `<stem>-xv-stage-<k>.md`), then `call` as one command in the background:

```text
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify_run.py start --area <output folder> --name <stem> --py ${user_config.python}
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify_run.py open --area <output folder> --name <stem> --stage <k> --work-folder <work folder> --file <name>=<source> --py ${user_config.python}
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify_run.py call --area <output folder> --name <stem> --stage <k> --model <model> --effort <effort> --py ${user_config.python}
```

Each command is one line and joins no other command with `;`, `&&` or a pipe, and each prints exactly one result line on standard output. A result line of `start` or `open` without `outcome=completed` stops the run at this stage as step 6 says, and `call` is not run. `open` is never run again after a `call` of the same run of the skill, because it starts the retries of the stage again. The runner gives codex the brief on standard input and runs it read only with this fixed argument list:

```text
codex exec --json --ignore-user-config -m <model> -c model_reasoning_effort=<effort> -s read-only --skip-git-repo-check -C <work folder> -o <answer file> "<instruction sentence and end line sentence>"
```

5. Wait for the completion notice of the call: the main waits for the completion notice and then reads the result line on standard output; never wait in a shell loop or with sleep, and never read the files of the call while it runs. A call can run for about 96 minutes, so it never runs in the foreground; when it ends with no result line, tell the user the text of the last notice line of the ledger, say that the line may come from an earlier call, and stop.
6. Read the result line: on `next=call` run the quota check and then the same `call` command again, and nothing else; on any result without `outcome=completed` tell the user the notice line (the text after `notice: `, or the result line when the command printed no notice line) word for word and stop at that stage.
7. Read the shell commands in the events file of the completed attempt (`<stem>-xv-S<k>-codex-a<n>-events.jsonl`, `<n>` from the `attempt=` field of the result line): every file read must be on the read list of the stage, and a file outside the work folder that is read means the stage is not accepted and the main tells the user its path; in S1 the name `<stem>-xv-claude-1.md` anywhere in the events file means the stage is not accepted, because neither the brief nor the instruction sentence names it; a read through a tool other than the shell is reported as an independence that could not be confirmed.

- On `outcome=completed` the runner has checked the answer against the stage table (Line shapes and how to read them) and written it to the output file of the stage; the main still checks the events file as step 7 says and the tree hash of a code target (see Code targets). When one of them fails, the main renames the output file to `<name>.rej<k>.md`, tells the user the reason in one line, and stops at that stage and does not call that stage again; this rejection spends no retry, and the output file does not stay as the result of the stage.

The instruction sentence of the command is, word for word:

```text
You are the codex lane of a cross verification. The brief is on standard input in every stage and stays in force; your task is the brief itself in stage 1 and the file stage-<k>.md in your working folder from stage 2 on. Read every file with shell commands such as cat or sed -n and with no other tool, so that your log shows what you read. Read nothing outside your working folder and write no file: your last message is the whole text of your output file.
```

- After this sentence the runner adds `This is stage <k>, attempt <n>; end your last message with the line end S<k> a<n>.`, and an answer whose last line is not that end line does not pass its check.
- The work folder is a new empty folder in the system temporary folder, outside the repository and the home folder, made for each codex call and named after the stem and the stage; it holds copies only, the runner builds it again from the sources of `open` when it is missing or differs, and the runner writes the answer, the attempt files and the output file by absolute path into the output folder.
- The runner calls codex again by itself, at most twice after the first attempt (after 1 and 5 minutes), for an answer that fails its check, a lost connection or an unknown failure; a failure that is not retried, and the end of the last retry, end the call with one notice line.

## Stage texts

- Copy a stage text word for word; fill in only file names, numbers and fixed values, and give it to a Claude lane in the prompt and to the codex lane as `stage-<k>.md`.
- S1 has no text of its own: both lanes read the brief.

### Brief text (S0)

The main writes this text as `<stem>-xv-brief.md` and fills in every `<...>`.

```text
# Cross verification brief <stem>

## 0. Nature
- Read only. Do not change the target or any other file. The Claude lane writes only the file on the Output file line of its prompt; if that write is refused it returns the whole text between a line --- output --- and a line --- end ---.
- The codex lane has no output file: its last message is the whole text of its output file.
- The aim is to break the target, not to pass it.
- Another reviewer works on its own. Do not look for or read any verdict or reply of this run that this brief or the text of your stage does not name.
- A Claude lane reads the file of another lane with the Read tool and never puts the name of a verdict file in a Bash command.
- Do not run tests, checkers or runners in the repository tree: a run leaves a __pycache__ folder there. Git read commands (git log, git show, git diff) and grep are allowed.
- A Claude lane may run tests in a copy made with git archive in a temporary folder and marks them (ran). A codex lane never runs tests.

## 1. What the user asked, word for word
<the request, quoted by the main>

## 2. What to read, and the fixed values
- Targets and fixed values: <paths with line count and sha256, or base, tip, tip-tree and the number of changed files>
- Sent to codex: <the scope and the list of the target files that lie in the work folder, each by its path relative to the repository root, the output of git diff counted once>; k is their number

## 3. What to break
<numbered questions>

## 4. H, M and L
- H: <what H means for this target>. Whatever a new session or the user loses, a step that cannot be undone, and a conflict with the user's request is H.
- M: <what M means for this target>
- L: <what L means for this target>

## 5. The shape of your verdict (at most 60 lines and 6,000 characters)
- Line 1: pass or needs changes.
- Line 2: H n · M n · L n. The three numbers add up to the number of numbered finding lines.
- From line 3, one line per finding: H1 · <where in the target> · <what is wrong and how to fix it> (read). Number each grade from 1. End each line with the evidence mark (read), (ran) or (inferred).
- Optional: one unnumbered line per part of the target, such as P3: dispatchable or P3: needs fix (H1, M2). Unnumbered lines are not counted.
- For the codex lane the runner's end line is the one line after these.
- No other line: no preface, no summary, no closing.
```

### Reply text (S2)

Both lanes get this text, each with the names of the files it reads.

```text
Stage 2 · reply to the other reviewer

- The brief stays in force. You are read only. Do not look for or read the reply of the other lane.
- Read: the brief, your own first verdict and the first verdict of the other lane. The names of the files: <file names>.
- Answer every numbered finding of the other lane's first verdict, in its order, with agree, disagree or conditional and a reason. A conditional answer states the condition under which you would agree.
- Name a finding by its lane and head: claude#H1, codex#M4.

Shape of your reply (at most 60 lines and 6,000 characters):
- Line 1: reply 1
- Line 2: agree a · disagree b · conditional c. The three numbers add up to the number of numbered findings of the other lane.
- From line 3, one line per finding of the other lane, in its order: codex#H1 · agree · <reason> (read), codex#H1 · disagree · <reason> (read) or codex#H1 · conditional · <condition and reason> (inferred). Each line ends with (read), (ran) or (inferred).
- After them, optional lines about your own findings, only to withdraw one or to change its grade after reading the other verdict: own claude#M3 · withdraw · <reason> (read) or own codex#H2 · regrade M · <reason> (read). These lines are not counted.
- For the codex lane the runner's end line is the one line after these.
- Write no new finding and no other line.
```

### Draft text (S3)

The codex lane gets this text.

```text
Stage 3 · draft of the agreement

- The brief stays in force. You are read only.
- Read: the brief, both first verdicts and both replies. The names of the files: <file names>.
- Sort the findings of both lanes into agreed items and open items.
  - Agreed: after stage 2 both lanes hold the same position, or one lane accepted a condition of the other in writing and the condition is written in the item.
  - Open: after stage 2 the positions still differ or a condition is not met. Write both positions, the user's options and the result of each option.
- For every condition that the other lane attached to one of your own findings, write an accepts: line that quotes the condition and take it into the item, or a rejects: line with the reason. Only an accepts: line moves an item from open to agreed.
- Every numbered finding of both first verdicts (claude#H1, codex#M4) appears in the closes: line of an item or in the dropped list, at least once and never in both. One finding can close several items.

Shape of the draft (at most 100 lines and 10,000 characters):
- Line 1: agreed or open. It is agreed only when the number of open items is 0.
- Line 2: agreed N · open M
- Section ## Agreed items. Per item: A1 · <part> · <H, M or L> · <what is wrong and how it is fixed>, then the accepts: lines it has, then closes: claude#H1, codex#M7
- Section ## Open items. Per item: O1 · <part> · <the dispute>, then - claude: <position>, - codex: <position>, - options: a <option> (result <result>) / b <option> (result <result>), then closes: ...
- Section ## dropped. Per dropped finding: - codex#M3 · <why it is dropped>
- Section ## Verdict per part, only when the brief asked for it: one line per part.
- For the codex lane the runner's end line is the one line after these.
- No other line.
```

### Agreed text (S4)

The Claude lane gets this text.

```text
Stage 4 · the agreed text

- The brief stays in force. The target is read only. You write one file: <output folder>/<stem>-xv-agreed.md.
- Read: both first verdicts, both replies and the draft of stage 3. The names of the files: <file names>.
- Write the agreed text on the base of the draft.
  - Fix an item of the draft that misstates a position of stage 1 or 2. Check what the target can show and give the evidence.
  - For every condition that the other lane attached to one of your own findings, write an accepts: line that quotes it and take it into the item, or keep the item open and say why.
  - To turn an open item into an agreed one, write an accepts: line that quotes the position or condition of the other lane that you take over. A condition that the other lane did not accept keeps its item open.
- Every numbered finding of stage 1 appears in the closes: line of an item or in the dropped list, at least once and never in both.

Shape (at most 120 lines and 12,000 characters):
- Line 1: agreed or open. It is agreed only when the number of open items is 0.
- Line 2: agreed N · open M
- Line 3: fixed: <the fixed values of the brief>
- Then the sections of stage 3 (## Agreed items, ## Open items, ## dropped, ## Verdict per part), with the accepts: lines.
- No other line.
```

### Confirmation text (S5)

The codex lane gets this text.

```text
Stage 5 · confirm

- The brief stays in force. You are read only.
- Read: the agreed text <file>, both first verdicts, both replies and the draft. The names of the files: <file names>.
- Check every item of the agreed text.
  - An agreed item: it states the positions of both lanes of stages 1 and 2 correctly; an accepts: line quotes the other lane correctly and the item holds the condition it takes over.
  - An open item: both positions, the options and their results are stated correctly, above all the position of the lane that did not write the text.
  - The finding numbers: every numbered finding of stage 1 is in a closes: line or in the dropped list, and a dropped reason does not misstate the other lane. An error here is an objection to the item or the dropped entry that holds the number.
  - Check what the target can show. Where you could not read the code, say so instead of judging it.
- Write no new finding.

Shape (at most 60 lines and 6,000 characters):
- Line 1: confirmed or objections. It is confirmed only when the number of objections is 0.
- Line 2: confirmed n · objections m. n plus m is the number of items of the agreed text, agreed plus open.
- From line 3, one line per item in the order of the text: A1 · confirmed · <reason> (read) or A3 · objection · <what is wrong and how to fix it> (read).
- After them, one line per dropped entry: dropped claude#L2 · confirmed · <reason> (read) or dropped claude#L2 · objection · <reason> (read). These lines are not counted in the two numbers, and one objection among them makes line 1 objections.
- For the codex lane the runner's end line is the one line after these.
- Each line ends with (read) or (inferred). No other line.
```

### Rewrite and second confirmation text (S6)

The first text goes to the Claude lane; the second goes to the codex lane after the first lane has written its file.

```text
Stage 6 · rewrite (for the Claude lane)

You write one file: <output folder>/<stem>-xv-agreed.r2.md. The agreed text of stage 4 stays as it is.
- Read: the confirmation of stage 5, the agreed text of stage 4, both first verdicts, both replies and the draft.
- Change only the items that the confirmation objected to. Copy every confirmed item word for word.
- If you do not accept an objection, keep the item and add a rejects: line with the quote of the objection and your reason.
- The rules and the shape of stage 4 stay in force, with the same limits. N and M count the items of this text.
```

```text
Stage 6 · confirm again (for the codex lane)

Stage 5 applies to the rewritten text <file of the rewritten text>; the text of stage 5 is the file stage-5.md of your working folder.
- You also check that every item you confirmed in stage 5 is carried over word for word and that every objection of stage 5 was answered, by a change or by a rejects: line.
- Your last message is your confirmation, in the shape of stage 5. n plus m is the number of items of the rewritten text.
```

## Line shapes and how to read them

| Stage | Line 1 | Line 2 | How it is read |
|---|---|---|---|
| first verdict (S1) | `pass` or `needs changes` | `H n · M n · L n` | the three numbers add up to the number of numbered finding lines; unnumbered lines are not counted |
| reply (S2) | `reply 1` | `agree a · disagree b · conditional c` | the three numbers add up to the number of numbered findings of the other lane's first verdict; every line carries a reason |
| draft, agreed text (S3, S4, S6) | `agreed` or `open` | `agreed N · open M` | line 1 is `agreed` only when M is 0; N counts the agreed items and M the open ones |
| confirmation (S5, S6) | `confirmed` or `objections` | `confirmed n · objections m` | n plus m is N plus M of the text that was confirmed; line 1 is `confirmed` only when m is 0 |

- The main counts every shape line of a Claude lane's output itself; a judging line whose counts do not add up, or a first line that does not match the table, is not accepted. The runner checks the answer of a codex call against the same table before it writes the output file.
- A rejected output of a Claude lane, and its output in a stage that is not accepted, is renamed to `<name>.rej<k>.md` (`<k>` from 1) and its stage is run once more for that lane; a second rejection of the same lane ends the run as stopped. The output of a codex call that is not accepted is renamed the same way and its stage is not called again (see A codex call).
- An item is agreed when both lanes hold the same position after S2, or when one lane accepted a condition of the other in writing and the condition is written in the item; every other item is open.
- An item moves from open to agreed only with an `accepts:` line that quotes the position or condition of the other lane that the writer takes over; a condition that no one accepts keeps its item open.
- A condition attached to a finding is answered by the lane that wrote the finding: the drafter of S3 (codex) answers the conditions attached to the findings of codex with `accepts:` or `rejects:`, and the writer of S4 (Claude) answers the conditions attached to the findings of Claude.
- Every numbered finding of S1 appears in the `closes:` line of an item or in the `dropped:` list, at least once, and never in both; the main counts them.
- In S5 and S6 the confirming lane reads S1, S2 and S3 as well as the agreed text; a finding missing from every item and every dropped entry, or a dropped reason that misstates the other lane, is an objection.
- A dropped entry is confirmed on a line of its own that is not counted in the two numbers, and an objection on such a line makes line 1 `objections`.
- N and M of S6 are those of `<stem>-xv-agreed.r2.md`; the confirmation of S6 compares n plus m with them.

## Quota check

Run the check with:

```text
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py check --py ${user_config.python}
```

- The check exits 0 when calls are possible and 2 in every other case.
- Run it right before every codex call, at most six times for one stem, and never for several calls at once.
- In a stage where both lanes run, run the check first and call the Claude lane only after it passed.
- On exit 2 do not call codex, do not retry, and do not put a Claude lane in its place.
- If the check fails before S1 starts no lane and the end state is not run; if it fails later keep every file already written, end as stopped, and name the last output file and the next stage.
- The `fallback-model` of the cross critic section is never read here.

## Limits and end states

| Limit | Value |
|---|---|
| confirmation calls | two: the confirmations of S5 and S6 |
| agreed-text rewrite | one: S6 |
| Claude cut retries | three retries for one stage; the retry of a call that was cut and wrote no output is not counted as a lane call |
| malformed-output rewrite | one for the Claude lane under one stem, for a malformed output or a stage that is not accepted; a second one ends the run as stopped; a codex call has no rewrite, its runner calls again by itself |
| codex attempts per stem | twelve, counted by the runner from the `attempt-start` lines of the ledger; one call runs at most three attempts |
| Claude lane calls per stem | five: four regular lanes (S1, S2, S4, S6) and one rewrite |

| End state | Condition | What the user gets |
|---|---|---|
| End state: complete | the confirmation of S5 or S6 is `confirmed` and M is 0 | the path of the agreed text and the agreed items in short |
| End state: open items | the confirmation has no objection and M is greater than 0 | every open item with both positions, the options and the result of each option |
| End state: objections left | the confirmation of S6 still has objections | the objections that are left and the position of each lane |
| End state: not run | the quota check before S1 failed | one line with the reason |
| End state: stopped | a later quota check failed, a Claude lane was cut again after its three retries, a lane gave a malformed output or was not accepted a second time, a codex call failed or was not accepted, a work folder had a wrong count a second time, or a limit would be exceeded | the last output file and the next stage |

- A call with the same stem never refills a limit: count the codex attempts from the `attempt-start` lines of the ledger `<stem>-xv-ledger.jsonl` and the rewrites from the rejected files.
- A Claude lane that is continued with SendMessage counts as one lane call; count the Claude lane calls from the output files and the rejected files of the stem.
- Raising a limit is the user's decision; this skill never raises one.
- End with a report to the user that gives the end state, the path of the agreed text, the agreed items in short, every open item with both positions, the options and their results, the `model-from` and `effort-from` values, the path of the sent list, and what codex could not read.

## Code targets

- For a code range write `base`, `tip`, `tip-tree` (from `git rev-parse <tip>^{tree}`) and the number of changed files into the brief; for a document write the line count and the sha256 of each file, and the blob hash when git tracks it.
- After every lane run the same commands again; a differing tree hash, a differing sha256 or a new line of `git status --short` means the stage is not accepted.
- Read the code with `git diff` and `git show` at the tip, never from the work tree, and copy to codex the output of `git diff` and the changed files as `git show` gives them.
- A Claude lane may run tests only in a copy that `git archive` of the tip made in a temporary folder, and marks what it ran with (ran); the codex lane never runs tests and marks (read) or (inferred).
- Give no test result to a lane before S1.

## Recording the run as an order

- In a session that records its work as orders, record the run as one order of the stage verification with `--area engine`, seal it before the first lane and before the brief is written, and list the files of the stage table, the stage texts, the ledger and the attempt files of the runner, the rejected files and `<stem>-xv-sent.md` as its write list.
- The role line of that order names the Claude lane (`general-purpose`, its model and its effort); the codex model and effort go into its context.
- Name that order as the stem of `--name`, so that every file named `<stem>-xv-` and a name is a file named after the order.
- The closing conditions of that order are that the agreed text exists as a file and that the confirmation of the run has its line `confirmed n · objections m` once; the registry row is written by the main after it has checked the return.

## Permission prompts

- Claude Code asks before each command of `cross_verify_run.py`, which runs `codex exec` itself, and before each git command, because this skill pre-approves only its two scripts; to run without prompts, add a rule for `cross_verify_run.py` and the git commands you accept to your own permission rules.
- Tell the user before the first stage which calls will ask.
