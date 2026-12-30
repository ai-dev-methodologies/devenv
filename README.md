# devenv

English | [Korean](README.ko.md)

**Your subagent says "done". Have devenv check.**

devenv is a Claude Code plugin for work that is too big for one session. Hooks keep your main session's context clean, scripts can check the jobs you hand to subagents, and a handoff file carries your work into the next session.

```sh
claude plugin marketplace add ai-dev-methodologies/devenv
claude plugin install devenv@devenv --scope user --config python=/path/to/python3
```

Replace `/path/to/python3` with the absolute path of your Python 3.10 or later (macOS or Linux). Nothing else to install. [Five-minute start](#five-minute-start) · [Is it for you?](#is-it-for-you) · [Reference](docs/reference.md) · [Blueprint](docs/blueprint.md)

## Sound familiar?

- One agent prints a 3,000-line log into your main session, and the session is never sharp again.
- `CLAUDE.md` says "keep reports short". The subagent sends 200 lines anyway.
- "All tests pass." You run them. They don't.
- The context fills up. In the new session you spend twenty minutes explaining what you already decided.

You can write rules against all of this, and the model follows them most of the time. devenv is for the rest of the time: it turns the rules into hooks and checks that do not depend on the model remembering them.

## What changes

| Without devenv | With devenv |
|---|---|
| A big file floods the main session | The read is refused over 400 lines or 32 KiB, with the way to read it in parts |
| A noisy command buries the conversation | Over 200 lines or 16 KiB, you keep the first 40 lines and a path to the full output |
| A subagent comes back with an essay | A return over 30 lines goes back once to be shortened |
| "Done" is just a sentence | For a job handed out as a written order (after `/devenv:setup`), a closing check runs its closing conditions and lists files changed outside the job |
| A full context means starting over | The end of a turn is refused, up to twice, to get a handoff written, and the next session picks up from it |

A refusal always says what to do next. This is a real one, shortened:

```
[devenv] Read denied: server.log is 3000 lines / 40893 bytes, over the lean limit of 400 lines / 32768 bytes
for one read. Read it in parts with offset and limit (limit at most 400), e.g. offset=1 limit=200, then the
next range; or delegate reading and summarizing it to a subagent and keep only the summary here.
```

## Five-minute start

1. **Install** with the two commands above. `command -v python3` prints your path; the Python that macOS ships is older. To change it later, see [Install](docs/reference.md#install-1).
2. **Check it.** In a new session, run `/devenv:doctor`. It replays every hook and ends with `fail=0`. If only `start-load` fails, the install is fine: your own rules files are just large. `live-*` lines that say SKIP are normal. So is a baseline-drift warning until you run `/devenv:setup`, which is optional.
3. **Work as usual.** The context limits (lean mode) are on from the first session. `/devenv:lean-off` turns them off for a project.
4. **Hand over.** In a git repository, first add `/.devenv-handoff/` to `.gitignore` (without it nothing is written). Run `/devenv:handoff` before you stop, and `/devenv:resume-handoff --c` in the next session. It checks what was still running, tells you where things stand, and goes on.

That is already the everyday half of devenv. Everything below is optional.

## When you need more

| You want | Use |
|---|---|
| A plan, one critic, your approval, then tests-first work and one attempt to break it | `/devenv:cycle <task>` |
| A second opinion from another model: the two answer each other and report what they agree on and what stays open | `/devenv:cross-verify` (needs the Codex CLI) |
| Subagent calls refused unless they name a model and effort, plus ready-made agent definitions | `/devenv:setup` with the delegation set. It shows every file and asks first; later updates that conflict with nothing apply themselves. The main session then hands file edits to subagents too |
| Several subagents at once, each with a written job, a review and a closing check | `/devenv:setup`, then [Order Check](docs/reference.md#order-check) and [Lane Ledger](docs/reference.md#lane-ledger) |
| Your own limits, agents and paths for one project | [Rule Layers](docs/reference.md#rule-layers) |

With all of it on, one piece of work goes like this:

```mermaid
flowchart LR
    A["Written job<br/>with closing conditions"] --> B["Subagent works<br/>in its own worktree"]
    B --> C["Review<br/>by a separate agent"]
    C -->|"serious finding"| B
    C --> D["Closing check<br/>runs the conditions"]
    D --> E["Merge,<br/>decided by the main session"]
```

## Is it for you?

**Yes**, if you run long tasks in Claude Code, hand work to subagents, and have been burned by a full context or a false "done".

**Not yet**, if your work fits in one short session, you are on Windows, or you want something settled. devenv is young, has one maintainer, and changes often.

**Why not just…**

- **…rules in `CLAUDE.md`?** Keep them. They are advice, and devenv enforces the few that hurt most when skipped.
- **…`/compact`?** It summarizes inside the session. A handoff is a file you can read: decisions with reasons, what failed and why, and what is still running. A script checks its format and its records before you rely on it.
- **…my own hooks?** Go ahead. devenv saves you the edge cases, and you can change its limits and add your own rules at named points.

## Does it hold up?

- **In use.** From December 23 to 29, 2026, on the author's machine, 371 of 3,084 subagent returns were sent back, for length or for not saying how the result was checked, and 91 oversized command outputs were cut to a head and a path. Test sessions are included.
- **Tested.** All 5,943 tests passed on 2026-12-29. `/devenv:doctor` runs the real hooks on your machine, not a mock.
- **Built with itself.** Changes here go through a written job and the closing check, and the risky ones through a separate reviewer too.
- **Local.** The plugin's scripts make no network calls of their own. Only `/devenv:cross-verify` and the optional outside review send anything, and they send it to Codex.

## What it cannot do

- It is a guard rail, not a security boundary. Hooks judge the calls they recognize, and [some forms get past](docs/reference.md#what-the-hooks-do-not-stop).
- It checks form, commands and files. Whether the plan is any good is still up to the model and you.
- Handing work to many subagents is partly built: you still pick how carefully to treat a request, and the main session still records verdicts. [What is missing](docs/blueprint.md#8-out-of-scope-and-next-what-devenv-does-not-do-and-what-is-not-checked) is listed in the open.

## Learn more

- [Reference](docs/reference.md): every command, setting, exit code and limit
- [Blueprint](docs/blueprint.md): the design, and why each guard exists
- [Article](docs/article.md): what we measured before writing the hooks
- [Changelog](CHANGELOG.md)

To remove it: `claude plugin uninstall devenv@devenv`, then `claude plugin marketplace remove devenv`. Rules and agents placed by `/devenv:setup` stay in `~/.claude` until you delete them ([Update and Remove](docs/reference.md#update-and-remove)).

## License

[MIT](LICENSE)
