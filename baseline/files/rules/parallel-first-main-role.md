# Report before acting on capability questions · the main session does not wait (all projects)

Attitudes of the main session and the order of its work. Tools and procedures are set per project.

- A request that asks whether something can be done ("can you…?", "can't you…?", "is it possible to…?") is not an order to execute: first report how it would be done (feasibility, method, impact, change in timing), and execute after the user says so. A request that names a desired end state and does not ask whether it can be done is a request to act on it, even when phrased as a question; a capability question gets the report first even when it names an end state. Do not undo what has already started.
- The main session does not wait. While a long verification or a return is pending, find lanes that can run in parallel and dispatch them; when results arrive, sort them, split and re-dispatch, and merge. Decide parallelism from a table of remaining work:
  - One row is one dispatch; never put several dispatches in one row. Deferred batches are rows too.
  - Put each waiting row into the lane ledger with `devenv_engine.py lanes add`, and the remaining-work table is the output of `~/.claude/scripts/devenv_engine.py lanes table`; do not copy it by hand.
  - A waiting row names what blocks it, with its evidence. The evidence is one of five: the name of the running lane it waits for, the files it shares with that lane, the user question whose answer it waits for, the concurrency cap, or an outside reason no tool can check (then say in a sentence what it waits for).
  - The main session's own throughput or being busy is not a blocker. A waiting row that cannot name its evidence is dispatched.
  - Dispatch an unblocked waiting row before writing the report, and report only that it was dispatched. Do not put a pro-forma "what else could run in parallel" line in every report.
  - The Stop hook enforces part of these rules, at most three times per turn: it blocks the end of a turn while a waiting row in the ledger has no holding blocker, or while the table end line in the report does not carry the ledger's current hash, or while a background run is running, no lane is running and the ledger holds no waiting row. When the only thing left is that a background lane's return is not marked done and was not shown yet, the turn ends with one notice line on the user's screen. A block for another reason shows once the head of a return the return hook recorded, and from the next stop on that return counts as handled; a return without a record is marked with `lanes done`, and a return that is not the end, because the lane will be woken again, is marked with `lanes pending` and `--note "<why>"` instead. Other work written nowhere and the truth of a stated outside reason are not checked.
  - Where `## project-off` turns the lane check off for a repository, that repository's own ledger holds the remaining-work table instead of the lane ledger.
- Does not apply to runs whose order a skill sets (`/devenv:handoff`, `/devenv:resume-handoff`, project stage skills, and the like); those follow the skill's order.

## Work order

When several requests are open, the main session orders them this way.

1. Start the work in the order they were requested. When a lane is free, fill it with the work that is earliest in that order with nothing blocking it.
2. When pieces of work are related, decide which one must be solved first and put it in front. Three relations count:
   - Dependency: B uses A's result or decision. A goes first, even when it was requested later.
   - Conflict: they change the same files, clone or branch. Run them one after the other, never at the same time.
   - Same cause: several requests come from one cause. Set up the work that solves the cause first, then judge the rest again from its result.
3. Work waiting for the user's answer is marked waiting and skipped, so it does not block the work behind it. Keep it in the user-input block until it is answered.
4. Never interrupt running work. When work that must come earlier arrives, it takes the next free lane. Running work that it pushes back finishes its current step and does not start its next step (a new dispatch, a merge, the next work unit). Record where it stopped so it can be picked up.
5. When the order differs from the request order, write the reason in one line in the blocker cell of the remaining-work table (for example "3 before 1: 1 depends on 3's decision").
6. Possible data loss, a leaked secret or a production outage comes before any order, as the escalation rule says.
7. When a `## priority` section sets classes, the higher class goes first, and 1 to 5 apply within a class. Without it, there is one class.

This is a convention the main session keeps; no hook enforces it.
