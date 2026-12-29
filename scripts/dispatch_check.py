#!/usr/bin/env python3
"""Dispatch-time check of an order file and its seal, the closing check, the merge of a closed order, and the audit
of one records area.

  dispatch_check.py order <order file> [--dry-run | --reseal <reason>] [--home <dir>]
  dispatch_check.py close <order file> [--judged C<n>[,C<n>...]] [--order-amended] [--timeout <seconds>]
                    [--sorted <key>[,<key>...] --reason <text>] [--triage r<round>:<commit | TD-n>=<H numbers>[,...]]
                    [--dry-run] [--home <dir>]
  dispatch_check.py close <order file> --abandon --reason <text> [--home <dir>]
  dispatch_check.py merge <order file> [--dry-run] [--home <dir>]
  dispatch_check.py live record <order file> <result file> [--home <dir>]
  dispatch_check.py plan <area folder> <name> --tree <worktree | .> --paths <path>[,<path>...] [--raise <grade>]
                    [--dry-run] [--home <dir>]
  dispatch_check.py audit <area folder> [--home <dir>]

An order is `<records_root>/<area>/<name>-order.md` in the main worktree (records_root from `rules_layer.py paths`
of the main worktree, `--strict` for records_root). Its labels are the Korean line heads in KO_LABELS and KO_WORDS;
lines inside ``` fences are not read. `order` runs these checks and prints one `order: <reason>` line per failure:

  O1   line 1 is the title; the header, goal, grade reason, role and write list lines appear once each (an ambiguity
       line, KO_LABELS "ambiguity", may be there or not and is not read);
       the closure section has at least one `- ` row; the goal line holds the clause mark (`C-`). The name does
       not end with a reserved ending (RESERVED_ENDINGS: those files are verdicts and main notes) and does not
       start with `main-` (MAIN_NOTE_PREFIX: `main-<order>.md` is a main note).
  O2   the area folder `<records_root>/<area>/` is a folder and holds the order directly.
  O3   implementation stage only (check_grade): the proposed grade of the write list and its widening lines
       (grade_paths, propose: each item read as the close reads it, item_places, each full path once, a folder
       when one spelling ends in `/`; records paths and the return file not counted; a path with a placeholder such
       as `<ROOT>` in it or its tree head, or an item whose reading raises, gives no proposal and fails, whatever
       else the order says; a path under a tree the order names is read against the deepest one, any other absolute
       or `~` path by its text and never as a gate path; a folder item is a test or a document as path_class
       tells, else two code paths; a test is a path under a TEST_DIRS folder or a TEST_NAME file; a document is a
       document or rule document that is not code by its suffix; anything else is code. A path a `gate: <glob>` line
       of the project layer's `## grade-gates` matches (rules_layer.grade_gates; `*` and `?` stay in one path part,
       `**` crosses them; a folder item above or below a glob's fixed head) is a gate path: ④; else two code paths
       or more ③, one code path or tests only ②, else ①. A wrong gate line fails with its line number; the user
       layer's section is not read and gives an `order: note:` line). A header grade below the proposal fails unless
       one line KO_LABELS "lowered" with a reason stands above the first `## ` heading; a header above it passes;
       that line empty or twice fails.
  O4   the header is `<area label> <area> · <grade label> <①..④> · <stage label> <stage>`, nothing else.
  O5   the role line is `<id> · <model> · <effort>`.
  O6   each closure row is `- C<n> · <kind>: <body> → <expectation>` with a kind of KINDS, numbers unique; run and
       grep0 bodies are one command in one pair of backticks; run expectations follow RUN_EXPECT; grep0 expects
       zero lines, files0 lists backticked paths and expects 0, verdict expects H 0, live names one branch of the
       write list and expects `green >= <n>`, n the number of all scenarios (1 or more), once in an order, registry
       names a file and a row head and expects a row count.
  O7   run and grep0 commands: no text outside the backticks, no shell connector token (CONNECTORS), not `cd`, not
       `bash -c`/`sh -c`, a program from PROGRAMS (git with read subcommands only, `-C <dir>` and `--no-pager`
       as its only options, no `--output`), the tree named when the order has a tree line (a row whose path
       arguments all sit under records_root is exempt), `unittest discover` without `-t`, and no `tests.<module>`
       whose module imports a sibling test module. The check stops connectors only: what an allowed program does
       when it runs is not judged.
  O8   grade ① has no judgement rows; implementation at grade ②, ③, ④ has 1, 1, 2 distinct verdict paths; a
       verdict path is `<area>/<name>-verdict.md`, at grade ④ also `<area>/<name>-judge-verdict.md`; a `main-*`
       file is a main note and never a verdict.
  O9   implementation at grade ③ or ④: an inherits line names, by its name alone, an order of the same area that
       passes O9 (no loop), or the prior line names goal verdicts of the area folder itself (a name ending in
       `-goal-verdict.md` or `-goal-verdict.r<N>.md`), each of whose latest file (the largest `.r<N>`, the plain
       file being 1) has line 2 `H 0 · M <n> · L <n>` and is, by its sha256, the round ledger's last round of its key
       (ledger_match, as X5). The closing check also takes the bytes the baseline seal entry of the order it closes
       holds for that file, whatever the ledger says (sealed_files). A latest file with H above 0 (held_problem; the
       grade is the header grade of the order checked, along the inherits chain too): at grade ③ it passes when the
       area holds the main note `main-<order>.md` of that verdict's order (its content is not read) and the round
       ledger (review_rounds.py) holds that file's bytes under its key, at the seal and the close alike; at grade ④
       it never passes the seal, a reseal or a dry run, and the closing check keeps the rule of the round cap (policy
       4b: that note, that ledger row and at least as many rounds as the cap).
  O10  the write list follows the grammar (fragments split by `;`, an optional tree head, items split by ` · `:
       a backticked path with an optional memo, a branch with its action, a new worktree; a tree head or path item
       that cannot be resolved, such as `~` of no user, fails naming it) and lists the return
       file `<area>/<name>-return.md` in an engine repository fragment (or as an absolute path). For `order` only,
       not for the close: when it lists the return file, the order text (anywhere in it) holds both closing labels
       X4 asks the return for, KO_LABELS "decisions" and "better" (check_return_heads).
  O11  an order under improve_root needs the project layer file, and git ignoring both it and the order
       (improve_layer_ok). A records_root outside improve_root (tracked records) skips this.
  O12  a closed marker `<improve_root>/state/dispatch-seal/<name>.closed` of an order in this area needs a
       registry row whose first cell is `<name>` or `<name>-order`, and a Completed registry row of an order
       sealed for this area needs a closed marker that is not abandoned (completed_unclosed; the first cell read
       with backticks and a `.md` and an `-order` ending dropped, report_name).

  O14  the raised-by line (KO_LABELS "raised", optional, read above the first `## ` heading) appears at most once
       and is `<T1|T2|T3> · <evidence path> · <added label> <value>` with the pair T1 -> the first value, T2 -> the
       second, T3 -> the third of KO_WORDS "raise_adds" (one parenthesis may follow the value). A `- `, `* ` or `+ `
       marker, indentation, `**`/`__` emphasis, a full-width colon and spaces before the colon do not make another
       label (header_lines, line_after). The evidence path is relative to the repository root and is judged as
       written: its folder is the area folder and its name ends in `-return.md` or matches `*-verdict*.md` (not
       a `main-*` note). It must exist, and the file a link leads to must be in the area folder too.
  O15  no line holds a placeholder `plan` writes (a `<<...>>` word equal to one of PLACEHOLDERS; other `<<` and `>>`
       text is not one), at every stage and in the close's check too (check_placeholders): one failure line with
       the line numbers, none of the order's text. The placeholder of a live row's count (LIVE_HOLDER) counts in a
       live row only.
  O16  implementation stage only (check_live), judged where O3 is: when a `live: <glob>` line of the project layer's
       `## live-gate` (rules_layer.live_gates) matches a path of the write list or its widening lines (live_paths),
       the order holds a live row for the one branch the write list names in the trees of those paths. A wrong line of
       the section fails with its number; a section without one gives an `order: note:` line. Ways of writing the list
       this does not read as a live path are stopped later: by X2 when a subfolder is given as the tree or a live path
       in a tree without a branch item is committed there, by M1 when the order names no tree of the branch.

  Premise (check_premise, `order` only): the rules file lines the order text cites as `path:line` outside fences
       (rules_layer.rule_cites: a file in a folder named rules, a file named CLAUDE.md, a file the premise section's
       rule-files lists, and the user layer's closed list) are read once (rules_layer.read_cite) for the seal. An
       order whose write list holds its question file (question_items: `<name>-question.md` directly in the area
       folder, widening lines included) fails for each cite outside the closed list and each line that cannot be
       read, while its seal is not written yet or its first entry holds premise; any other order is only read. A
       reseal keeps the line its baseline entry holds for a cite.

  Structure gate (`order` only: the seal, `--reseal` and `--dry-run`, never `close` or `close --abandon`): the order
       name is a unit of the round ledger (review_rounds.gate_problem), judged even when the order has a closed
       marker. A unit that needs a structure review fails unless the user's word opens it; after a structure verdict
       the chosen option line in main-<name>.md is needed, and from the second structure review on the user's
       decision too, both read by running review_exempt.py check --require-key-in-question (with `--home` that check
       always refuses: it reads no transcript then). A ledger that cannot be read is a failure.

Grade line (grade_line, G5): for an implementation order `order` prints GRADE_LINE_TEXT, `grade: proposed <grade>
(<reason>) · header <grade>` (`unavailable` for a proposal or a header grade it could not read; the reason is fixed
words and numbers only, GRADE_LINE), right after the PASS line or the last failure line; an exit 3 prints none.
Warning (grade_warnings, the one place that judges it): `order` prints the `WARNING:` line W4 after its other
output and never changes the exit code: an error while judging it (warnings_of) is one `WARNING: grade warnings
skipped (<error class>)` line. It is read only where the stage is implementation:
  W4  grade ① to ③ and a line above the first `## ` heading, `<upgrade label> <values>` or `Upgrade basis: <values>`
      (label variants as in O14), has a value ① or 1: values split at `·`, `,` and `/`, text in parentheses left
      out, and only the first token of a value counts (① to ④, or one digit 1 to 4 alone, not the 1 of 1st).
Failure lines come before the grade line and the warning lines in one output. After a pass only (no failure line), an implementation
order whose tree line names a branch (`<branch word> `<name>``, a name of BRANCH_NAME; text only, no git) that no
branch item of the write list names gets one BRANCH_WARNING_TEXT line (tree_branch_warnings), and for an
implementation order a seal step that passes (a first seal, a reseal entry, the call that takes it) prints one
SEALED_NOTE_TEXT line with the number of
fixed files of the baseline entry (sealed_note). The Agent gate (hook_agent.py) hands the grade line and the warning
lines of a passing check, these two included, to the model.

Repository: the Agent gate runs the check in the calling repository's toplevel, so the order's main worktree
(`git rev-parse --git-common-dir`) must be the current folder's. An order of another repository, or a current
folder outside git, fails (exit 6) before the checks are read: a decoy order elsewhere would hold none of this
repository's records. With `--dry-run` this is one `order: note:` line and does not fail.

Seal (O13): when every check passes, `order` writes `<improve_root>/state/dispatch-seal/<name>.json` once, through
a temporary file linked into place (a seal that is there already is never replaced). It holds one entry: the time,
the fingerprint of every file of the area folder (evidence_seal.fingerprint: the registry pair `_registry.md` and
`_tech-debt.md` as append files, every other file fixed by sha256; the order itself included), the text of the
registry pair and of the order, the links of the area folder, the HEAD of every tree of the write list with the
content of each path its `git status` names and `on`, the branch it is on (`git symbolic-ref`; null when detached,
unread or not there yet) (a tree with no HEAD yet keeps the engine repository's HEAD as its base), every local
branch with its commit, the `git worktree list` paths, and the `git status` paths and content
of every other worktree, and `premise`: the cited rules file lines (check_premise) with the premise section's
rule-files. The first entry decides whether the close asks for question files: an entry written before the premise
check holds no `premise`, and a reseal does not change what the first entry holds. An entry records the order bytes
the checks read or is not written (checked_entry, G3): when the order file changed after it was read, the seal and
the reseal fail (exit 6, nothing written) and ask for the check to run again.
Left out of the area, at seal and at close: `__pycache__` and every path part that
starts with a dot (a tool's state folder, dot files). A second `order` call exits 6 while the seal is there.
The seal holds absolute paths, the registry and order texts and the worktree list, so it is written only where git
ignores it: a seal path git does not ignore (an improve_root that is tracked) is exit 3, `improve_root must be
git-ignored`, and nothing is written. A git command the seal needs (branches, worktrees) that fails is exit 3 too.
`--reseal <reason>` (the main session, from Bash; one line, no control or format character, else exit 2) runs the
checks and appends a new entry with the reason; the earlier entries stay. The next `order` call (the Agent gate's) passes once on an entry that is a reseal not used
yet and marks it used. `--dry-run` writes nothing and passes when the checks pass, a seal there or not; with
`--reseal` it is a usage error. A seal whose area is not this order's (an order of the same name in another area)
fails `order` and `close` alike.

Close (`close`, X0 to X9): the main session runs it after the return, before it writes the registry row.
  X0  O1, O2, O4 to O11, O14 and O15 again (the registry check O12 is left out; O9 at grade ④ with the round cap rule),
      O3 and O16 only with `--order-amended` (with the widening lines and the gate globs of now), and each test module a
      run row names (`discover -p`, `tests.<module>`) exists in the row's tree.
  X1  the seal is there, belongs to this order's area, and its baseline entry is older than the return file; the
      area folder against that entry (evidence_seal.compare, plus the files that are new). The baseline (baseline)
      is the last entry `--reseal` wrote, a reason that is not blank, else the first entry; any later entry
      without such a reason fails (`close: seal entry without reason: entry <n>`) and is never the baseline. A pair file must keep every
      sealed line in order (rows are only added; records.py rewrites `_tech-debt.md` through os.replace, so the
      line rule decides, not the append rule), and a pair file new since the seal fails. A changed, removed or new
      file named after this order (a link counts as a file) fails unless it is a write list item (an absolute path
      item of any fragment included) or a new verdict of this order (`<name>-verdict*.md`,
      `<name>-judge-verdict*.md`, `<name>-structure-verdict.md` and its rounds `<name>-structure-verdict.r<N>.md`;
      a verdict there at the seal may not change, even
      when a write list item covers it); the order itself may change only
      with `--order-amended`, by text appended after the after-dispatch section heading. Lines added to a pair
      file are listed for the main session (`(+n lines)`). A file named after
      another order (the longest order name wins) is listed for the main session when that order has a seal or
      was in the area at this seal, and so is a main note (`main-*.md`, `*-main.md`, `*-decision.md`). Any other
      path has no source: it fails, or is listed for the main session while another order of the area was open
      (masks: sealed, and closed after this seal entry and not abandoned, or not closed and no close of it failed
      after its own baseline).
  X2  each tree of the write list (fragments of one tree read as one list) must be readable: a tree that is gone or
      not a tree, a git command that fails there, or a HEAD that no longer holds the sealed commit is `close:
      <tree>: cannot be checked (<why>)`. The paths it changed after the seal (changed_since) are write list items
      of that tree (a folder item covers what is under it; with `--order-amended` the widening lines of the
      after-dispatch section count too, each item for the tree its head names, fragments_of): the paths of the
      commits no sealed commit reaches (so a merge of work there at the seal brings none, and a merge of work
      made after it brings its paths), what such a merge commit holds apart from merging its two parents
      (merge_changes, `git merge-tree --write-tree`: a conflict resolution or a change put into the merge; git
      cannot tell for a merge of more parents, which cannot be checked), and each `git status` path whose content
      differs from the seal (so a path dirty before the seal counts only when it changes). A path dirty at the seal
      whose content at HEAD and in the tree is still the sealed one is not counted again and is shown as `close:
      main to sort: pre-seal: <tree>: <path>`. The start is the sealed HEAD; for a tree without one, fork_point. In
      tree `.` the area folder is X1's. Once the order was resealed, a tree on a branch item of this order and a
      linked worktree of this repository are compared with the first seal entry that names them too (before_reseal;
      found by path, a moved one by tree_id): a path outside the write list (the widening lines of the sealed text included) that the tree
      still holds otherwise, in HEAD or in `git status`, is `close: <tree>: <path> changed outside the write list
      before the last reseal`, with the key of any path line, and `cannot be checked (git cannot compare it with the
      first seal)` when git cannot tell. So a path taken off the write list at a reseal fails for its earlier change
      too: a fix pass only adds to the list. Left out is what a branch of the first seal's map brought and HEAD holds
      as it came, up to that branch's commit in the baseline; a branch item, and a branch the lane's tree stands on
      now or stood on at any seal (a tree the baseline no longer names included), never counts as one. A merge of a
      remote branch ahead of the local one fails, and its line names the next step. Limits: only what came from a branch made between the two seals is caught of
      what was merged in before the reseal; what came through the integration branch or another branch of the first
      seal shows only as `resealed:` lines, as do branches, worktrees, area files and what changed in other worktrees
      or in the main worktree. A main worktree on a branch item of this order is compared, not only shown: `--sorted`
      confirms what the main session changed there. Every other worktree of the seal must keep its `git status`
      content and still be there. A branch item's first-parent commits and merges since the seal match its action; any
      other branch that moved, appeared or went fails, and so does a worktree that is new and not a worktree item. A git
      command that fails is never read as zero or an empty list: `close: branches: cannot be checked`, `close:
      worktrees: cannot be checked`, `close: branch <name>: cannot be checked`. A path, branch or worktree the
      sealed write list of an order open alongside names (open_alongside) is a `close: other open order <name>:
      ...` line, not a failure. An order not closed whose close ran and failed after its own baseline (the last
      line of `<name>.close-fail` beside the seal is later than its last reseal entry, else its first entry) masks
      nothing; a reseal starts a fix pass and lifts the failures before it. An abandoned order masks nothing; a
      closed one masks when it closed after this seal entry. `--sorted <key>,...` with `--reason <text>` confirms X2
      failures the main session sorted (key: a branch name, a worktree path, `<tree>:<path>`, or a tree for all
      its paths): each is shown as `close: CONFIRMED (--sorted): ...`, each key as `close: sorted key <key>: <n>
      lines`, and the closed marker keeps the keys, the reason and the confirmed lines. A `cannot be checked` line
      (a tree of the write list, another worktree, branches, worktrees, a branch count) is never confirmed. Each
      tree's HEAD id and branch are read once and only those values are used (K0); a HEAD that cannot be read in a
      repository with commits is `close: <tree>: cannot be checked (HEAD cannot be read)` (T3). After `--sorted`,
      the failures the merge records of `dispatch merge` explain are confirmed on their own (merge_records,
      merged_way): a record is usable when its git common folder is this repository's, it was made after this seal
      entry and its order is closed and not abandoned; a record line counts only with the done line merge_order
      puts after it, both whole lines ending with a line feed. A tree of the write list stands (A1) when its seal
      entry records the branch it was on (a name A5 takes), the seal's
      branch map holds that branch at the tree's sealed HEAD, it is on that branch now, the branch is not a branch
      item of this order, and following first parents from HEAD reaches the sealed HEAD after one commit or more,
      each the merge of a usable record with exactly those two parents, that branch as `into` and this tree as
      `tree`. Then the line of that branch moving is confirmed when it moved from that sealed value to the HEAD X2
      read (A2; no other branch line), and each path line of that tree whose path is in the `paths` of one of those
      records, is no submodule pointer (G8), and is in `git status` neither at the seal (a seal without status
      confirms none) nor now (A3); a name with U+FFFD, a control or format character, a backslash or a space at
      either end is never confirmed (A5), and a tree whose log names X2 could not read whole (a line feed at an end,
      a carriage return, bytes that are not UTF-8) confirms no path line. The line of a worktree new since the seal
      is confirmed when the closed marker of a record on such a way names that worktree root as the `tree` of the
      record's branch, its HEAD is the record's `tip`, `git status` (no submodule setting hiding a change) is clean
      and its git toplevel and common folder are that root and this repository's (G1, Q2); the line leans on the
      tree whose way holds that record, even when that tree's own lines were sorted (Q1); no line of a worktree that
      went and no branch that appeared or went is. Each shows as `close: CONFIRMED (auto: engine merge <12 hex> of
      <order>): ...`. At the end, after the rows, every tree a confirmation leans on and every confirmed worktree are
      read again, all `git status` first, then HEADs, branches and checkouts, and last the branch tips by their
      exact refs (G6, Q3, Q5), and then only the marker is written: when one of them is not what X2 read or cannot
      be read, the lines leaning on it fail, and a confirmed path that `git status` names now fails. There too every
      tree whose HEAD K0 read is read again, records or not: a HEAD that moved or cannot be read is a failure no key
      confirms, `close: <tree>: HEAD moved during the close (...)` (U2). Such a close reads everything once more by
      itself, from the order file on, when nothing but that move stands against it (why_not_again): every row passed,
      each python run row is kept (X3), no `--sorted` was given, the tree that moved is not the one of the order's
      tree line, and the order's text and its last seal entry are the ones it read first. The rules are the same in
      that second read, and a tree that moved between the two by anything but engine merges, or is back where it was,
      fails (merged_way from the HEAD the first read saw, over the one it saw at its end), as does an order or a seal
      that changed between the two. It shows `close: main to sort: <tree> moved during the close (...); everything was
      read again`, or `close: main to sort: not read again: <why>`. A path whose submodule lookup fails is not
      confirmed and is named in a `close: main to sort: auto:` line (U8). Every git call
      of the engine runs without replacement objects (`GIT_NO_REPLACE_OBJECTS`, Q4). A tree that does not stand
      while there are usable records and still has
      a failure line gets a `close: main to sort: auto: ...` line with the reason (A6), and the record lines that
      cannot be read (nested too deep or not whole included) are counted in one such line. A closed order whose
      marker holds `list` masks with that list (2.5; a marker without it, as before), and it closed when its
      marker's `first_closed` says (else, for a marker read whole without it, the marker file's time; a marker that
      cannot be read whole masks nothing, with a note, U4). A close that passes writes in its marker `common`
      (K1), `branches` (K2: per branch item the tip X2 read, the tree of the write list on that branch at that tip
      when it is a worktree root `git worktree list` names whose own git toplevel and common folder are that root
      and this repository's, and that tree's write list paths with the widening lines; that tree read again after
      the rows (basis_now, U1): a tip of null with `uncommitted` for tracked changes not committed, with `untracked`
      for a file git neither tracks nor ignores, either also when it cannot be read, and null when the branch
      moved), `list`
      (K3: the write list of the baseline entry's order text, as fragments), `auto` (K4: key, line and merge commit
      of each line confirmed on its own) and `first_closed` (T2: the time in ns of the order's first close, kept
      when it closes again). Paths and names come from git as bytes split at git's own
      separators; a line reads as it did before, and a name that does not come through whole is only kept from
      these confirmations (G5).
  X3  run, grep0 and files0 rows run again, without a shell, in the toplevel, each within `--timeout` (default
      DEFAULT_TIMEOUT seconds; at the limit the process group gets SIGTERM and, TERM_GRACE seconds later,
      SIGKILL; TERM_GRACE seconds after that the pipes a process of another session still holds are closed). run: `exit <n>`; `OK` (exit 0, the last
      stderr line starts with OK) and `OK · Ran >= <n>`; `<n>` lines of stdout; stdout trimmed equal to `<n>` or
      to the backticked text, these three with exit 0; the one exception is a command that starts with `grep`, whose
      stdout `0` with exit 1 (`grep -c` that counts 0) meets an expected `0`. grep0 passes on exit 1 only. files0
      passes when no path or glob matches. No row runs without a seal or after the order changed without
      `--order-amended`. A run row (it may run long) does not run either when a check before the rows failed: it is
      shown as `FAIL · not run: another check failed first; repair it and close again` and is not in the count of
      `close: FAIL <n>`. grep0 and files0 rows run then, and a verdict, live, registry or judgement row that fails
      stops no run row.
      A run row `uv run ... --directory <tree> ... python ...` in the linked worktree of the tree line that passed is
      kept in `run-rows.jsonl` beside the seals, one JSON line with its done line as a merge record has. A later close
      whose basis is the same (row_basis: order, area, repository, seal entry, the row's whole text, tree, HEAD and
      the versions of python, uv and git) does not run it again for KEPT_HOURS hours and shows `<detail> · passed at
      <12 hex> on <time>, not run again`; HEAD and last `git status` are read once more, and the answer is taken at
      that last look (tree_stands). The basis is read before and after the run and must be the same; a tree
      with a change not committed or a file not tracked, a command that names a place outside the tree (OUTSIDE), a
      run that failed or timed out and a tool whose version cannot be read keep nothing. Rows that run `git`, `grep` or
      `test`, or python in another form, always run.
      A line `unstable <file>: ...` a python run row prints (test_runner.py: it failed beside other files and passed
      alone) is added to that row's line and the file named in `close: main to sort: unstable: <file>`, also when the
      row is a kept one; the marker of a close that passes then keeps `unstable`.
  X4  the return file has a line that starts (after `- `) with each of the two closing labels or its English pair
      (CLOSING_ENGLISH; a failure names the Korean label), and one that starts
      with `C<n>` for every run, grep0 and files0 row.
  X5  verdict rows: the latest file of the row's lane (the largest `.r<N>`) has a round ledger row under its key
      with its sha256, the ledger's last round of that key (the largest round) is that file, and it says H 0
      (line 2 of the file is not read). Removing or changing a later recorded round therefore fails.
      `--triage` (triage_check) takes the row of `<name>-judge-verdict.md` with H above 0 as CONFIRMED when each H of
      that round goes once to a commit (on a branch of the write list, made after the verdict was recorded and before
      the last round of the first review, which says H 0) or to an open debt line of the area (`records debt`: the H
      number, `Basis:`, an impact of medium or low, that verdict as its source); an H whose line does not say a stall
      or a document mismatch alone goes to a debt line only on the user's answer (exempt_check, key
      `<name>-judge-open-H<n>`, the verdict's round). What such a line looks like is one closed form (triage_weight), and
      the verdict must be an answer the cross-verify runner's ledger holds (triage_source). Open only where triage_shut
      finds nothing against it: the outside second-judgment lane, `judge-triage: on` in the account's user layer, a Bash
      guard that refuses writing that line; else one `close: --triage: <why>` line, exit 6 and nothing checked, before
      the closed marker is touched. The marker of a close that passes keeps `triage`. A close without the option prints
      what it printed before.
  X6  registry rows: the number of lines of the file that start with the row head is the expected count; the
      detail names how many of them the sealed text did not hold.
  X7  judgement rows pass only when `--judged` names them (shown as CONFIRMED); one whose body names a verdict
      path is also judged as in X5.
  X8  question files (question_problems), only for an order whose first seal entry holds premise: each question
      file (question_items) must exist; for each rules file line it cites (read with the baseline entry's
      rule-files) the baseline entry must hold that line, a line headed KO_LABELS "rule_line" must show the cite in
      backticks and the whole held line in 「」 (equal after the spaces around it are dropped), and the file must
      hold a KO_LABELS "keep_type" line and an "act_type" line with a value; a cite outside the closed list fails.
      Lines inside code fences are not read, the two types are not judged, and no rules file is read again: the
      baseline entry's lines decide. Each failure is a `close: question:` line.
      The refusal for a cite the baseline entry holds with the reason it was not read gives that reason.
      The close of a resealed order reads the cited lines again only to list the ones that read differently now or
      cannot be read now (premise_changes); the verdict still comes from the baseline entry's lines.
  X9  live rows (live_check), in a dry run too: the last live result of this order at the tip X2 read for the row's
      branch says red 0, unrun 0 and at least the row's count green, the kept copy of its result file has the recorded
      sha256 and says the same as the ledger line, and no ledger line after it is one that cannot be read. After the
      rows the branch's exact ref and the last result are read again; a move or a result not green fails. The marker
      of a close that passes keeps `live` ({branch, commit, k}); only an order with a live row gets that key.
Output: one `order:` or `close:` line per failed check, `close: main to sort: <path> (<reason>)`, `close: main to
sort: pre-seal: ...` and `close: other open order <name>: ...` lines, `close: main to sort: resealed: ...` lines for
what differs between the first entry and the baseline (tree HEADs and git status content, branches, worktrees and
the status content of the other worktrees, area files; reseal_changes; a commit without the names of its paths), for
a resealed order with a question file
`close: main to sort: resealed: rules line <cite> ...` lines for the cited rules lines that read differently now or
cannot be read now (premise_changes), with `--order-amended` `close: main to
sort: amended: <line>` for every line appended to the sealed order and `close: main to sort: amended: widened:
<tree>: <item>` for every widened item (amended_lines), `close: main to sort: auto: ...` lines (X2), the lines of X2
and X3 about a second read, unstable files and `close: main to sort: C<n> is not kept for the next close (<why>)`,
`close: CONFIRMED (--sorted): ...`, `close: CONFIRMED (auto: engine merge ...): ...` and `close: sorted key ...`
lines, one line per row `C<n> · <kind> · PASS|FAIL|CONFIRMED · <detail>`, `close: resealed: <reason> (entry
<n>, <time>)` per reseal entry (the main session matches them with its own reseals), one `close: verdicts used: <path> (round <n>, sha256 <12 hex>), ...` line when X5 or X7 confirmed a
verdict, one `close: kept: C<n>, ...` line for the run rows it kept (X3), then `close: PASS` (after it wrote `<name>.closed` beside the seal, and after `close: next:`, the registry
command) or `close: FAIL <n>`. A failed close of an order with its seal appends one line `<ns> <time> failed <n>`
to `<name>.close-fail` beside the seal (record_close_fail; a file of its own, not a seal field: the seal's entries
are the baseline and the Stop compare reads a changed seal header as a rewrite; the Stop compare watches the file
as an append file). With `--dry-run`, an improve_root git does not ignore is one `order: note:` line. Text from files and arguments is printed on one line
(one_line).
A close of an order closed before first adds `undone` (the time) to its closed marker, before it reads the order file
(undo_close; exit 3 and nothing checked when it cannot), and only a close that passes writes a marker without it: a
close that fails, stops or is killed leaves the order not closed for `merge`, a Completed row and the registry checks.

`close --abandon --reason <text>` (the main session gives up a sealed order that is not closed) writes the closed
marker with `"abandoned": true` and the reason, and prints the registry command with the status Superseded: the
order no longer masks another one, and records.py takes no Completed row for it.

`close --dry-run` runs no run, grep0 or files0 row, writes no closed marker and no close-fail record, and exits 0 only when every other check passes. A merge commit made after the seal is still read through git merge-tree, which may write git objects, as in a real close.
It checks in the order `close` does and prints the same lines in the same order, except that a row it did not run
shows `not run: dry run` (or the reason an earlier check gave) and no `close: next:` line is printed. The last line
is `close: DRY-RUN PASS (<k> rows not run)` with exit 0, or `close: DRY-RUN FAIL <f> (<k> rows not run)` with exit 6;
k counts the run, grep0 and files0 rows and f the failure lines and the verdict, registry and judgement rows that
fail (the rows not run are not in f). It takes the options of `close` except `--abandon` (a usage error, exit 2).

`merge <order file>` (the main session, like `order` and `close`) merges the one branch of a closed order into the
branch of the current tree (the toplevel of the folder it runs in, read whole) with a merge commit, after these
checks, each failure one `merge: <reason>` line and exit 6 before anything is merged: M1 the order file is the one
in its area folder (U6), the order is closed, not abandoned, and its marker is not `undone`, names it (`order`, T5) and
holds `common` equal to this repository's and `branches` with exactly one item whose `tip` is a full commit id (a tip the
close left null for changes not committed or files not tracked is told as such, T1, U1) and whose `tree` is not
null, and for an order with a live row or a marker with `live`, that result is one of the tip and still passes X9
with the count of the row now when that is larger (judged once more right before the branch moves);
M2 the branch, read by its exact ref (`show-ref --verify`, Q5; a tag of
that name is no branch), is at that tip; M3 the current tree is on a branch other than that one, with no merge,
rebase, cherry-pick or revert in progress (a `sequencer` folder included, T6) and no change of a tracked path; M4
`git merge-tree --write-tree` makes a tree without a conflict, and the paths it changes (read as bytes) are one or
more, UTF-8, free of control and format characters and U+FFFD, and each allowed by the marker's `paths` of that
branch; none of them, and no folder above one (U7), is a file git does not track in the current tree (G9), and
when the current tree is the main worktree none is a `.gitignore` in the folder of the merge records or above it
(G10: whether git ignores them after the merge cannot be read before). M5 the engine makes the merge commit of
that tree itself (`git commit-tree`, the parents the branch's tip and the merged tip); while the tree is still on
that branch at that tip with nothing unfinished and an index it can refresh, it moves the branch to that commit
only from that tip (`git update-ref <ref> <new> <base>`, git's compare and swap, G3), and the working tree follows
(`git read-tree -m -u`; when it cannot, the branch is set back the same way and the output says the index and the
working tree may be left half changed, Q7); no git call after the move has its result left unread, and when
`update-ref` itself fails the exact ref is read again (T4): a branch at the merge commit is never set back, as
another merge of the order in the same second makes the same commit (U3: with its record there, exit 0 `already
merged and recorded`, else exit 6 with the state), and a ref that cannot be read again after a move or a set back
that failed is an outcome that cannot be known, named (U5); a tree that went to another branch is told with both
branches (U5). Nothing moved means nothing merged (the commit is left unreachable). When afterwards the tree is
not on that branch, the branch is not at that commit, or the merge state of the tree cannot be read or is
unfinished (G9), the merge commit is left without a record (exit 6). No commit the engine did not make is ever
recorded, and no git call reads replacement objects (Q4). M6 git must still ignore the merge records; then, under a
lock on the seal folder, the file with one JSON line and its done line added (an incomplete last piece set aside as
a line that never reads, Q6) is written to a temporary file, synced, read back and put in place (os.replace, G2),
and only then `merge: PASS <order> <12 hex>` is printed (a record that cannot be written is exit 3). `--dry-run`
runs M1 to M4.
The record path must be one git ignores (exit 3).

`live record <order file> <result file>` (the main session; live_record) records the live result of an order: what
the scenarios gave when they were run for real at one commit. The result file holds one line LIVE_TEMPLATE, written
by the session that ran them. The order must be sealed and unchanged since (text appended after dispatch aside), hold
a live row and be the order the line names, and the commit be the tip of that row's branch; a result whose three
numbers sum to less than an earlier one of the commit is refused, since a result covers every scenario. It then writes
a copy of the file to `live/` beside the seals and appends one JSON line to `live.jsonl` there (the same file, so the
Stop compare sees an append). A refusal is one `live: <reason>` line, exit 6, and writes nothing.

`plan <area folder> <name> --tree <tree> --paths <paths>` (gradeplan U2, the main session) writes the template of an
implementation order `<area folder>/<name>-order.md` once: the area folder and the name are judged first as O1 and
O2 judge an order's place (plan_name_problem; an area folder directly under records_root with an AREA_RE name that is
not the state folder), then the write list built from `--tree` (relative to the toplevel as tree_path reads it, or
`.`) and `--paths` is read by check_grade from the template's bytes (Order with `raw`), `--raise` above the proposal
becomes the header grade and below it fails, the procedure of the grade (PLAN_STEPS: role words and the confirming
rounds; the only lane name is the second-judgment lane rules_layer.second_judgment reads) is printed as `procedure:`
lines after the grade line, the lane of each role for that grade (rules_layer.lanes, the `lanes-for` lines) as
`lanes:` lines after them, and the template (plan_template: a role line holding the grade's implementation lane
`<type> · <model> · <effort>`, or, when the lanes cannot be read, the placeholders the main session fills and one
`lanes:` line with the reason, the exit code unchanged; the closure rows, a live row among them when O16 asks for one, the return format, PLACEHOLDERS in the form each line takes) is checked from its bytes with SAMPLES in its placeholders (check_order with `raw`). It
is written only when nothing fails but the goal verdict that does not exist yet (PRIOR_MISSING, the whole line) or
whose latest round has H left (o.held), told in one `plan: note:` line with what opens the seal at that grade; a
failure of the area or the setup (o.env) is printed as it is, any other as an engine defect, and nothing is written.
It never overwrites (an existing path, a link included, fails, `--dry-run` too) and writes no other file. A seal of
the name another area owns, or one that cannot be read, refuses the name (exit 6). In the write list a path that is a
folder of the tree gets its `/`, and a tree not there yet gets its new-worktree item; a `~` tree is written expanded
in every place (tree head, tree line, run rows), as no shell expands a run row. An argument with `~` of no user or a character UTF-8 cannot hold (Cs) is exit 2.
`--dry-run` prints the template instead. Exit 0, 2 (an argument outside these rules), 3, or 6 (refused).

`audit` lists, for one area folder, the closed orders without a registry row and the Completed registry rows of
orders sealed for the area without a closed marker or with an abandoned one (each a failure), and, shown only, the
sealed orders not closed yet and those closed before whose last closing check did not pass (marker `undone`).

`--home <dir>` replaces the home whose `.claude/devenv.local.md` is the user layer (tests and replay only).

Exit codes: 0 pass, 2 usage, 3 configuration or file (the order cannot be read, records_root does not resolve),
6 a check failed. Exit 3 also covers a seal, closed marker, merge record or live result that cannot be written. Exit 4
is left out: the fixed entry script uses it for "engine not found".
"""
from __future__ import annotations

import errno
import fnmatch
import glob
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parent
EXIT_USAGE, EXIT_CONFIG, EXIT_FAIL = 2, 3, 6
ORDER_SUFFIX, RETURN_SUFFIX = "-order.md", "-return.md"
RESERVED_ENDINGS = ("-judge", "-goal", "-main", "-structure")  # verdict and main-note names, never an order name
MAIN_NOTE_PREFIX = "main-"  # `main-<order>.md`: the main session's notes, never a verdict nor an order
GOAL_VERDICT = re.compile(r"(.+)-goal-verdict(?:\.r[1-9][0-9]*)?\.md")  # a goal review verdict, group 1 its order
SEAL_PARTS = ("state", "dispatch-seal")  # under improve_root: `<name>.json` seals, `<name>.closed` markers
REGISTRY = "_registry.md"
PAIR = (REGISTRY, "_tech-debt.md")  # records.py REGISTRY, DEBT: the registry pair, whose rows are only added
SEAL_VERSION = 1
DEFAULT_TIMEOUT = 900  # seconds per closing row
TERM_GRACE = 5  # seconds between SIGTERM and SIGKILL to the process group of a closing row that timed out
CLOSE_FAIL = ".close-fail"  # `<name>.close-fail` beside the seal: the times a close of the order failed
MERGES = "merges.jsonl"  # beside the seals: one JSON line per merge `dispatch merge` made (merge_order)
RUN_ROWS = "run-rows.jsonl"  # beside the seals: one JSON line per python run row that passed (keep_row)
KEPT_HOURS = 24  # how long a kept run row stands
LOCK_WAIT = 10  # seconds a run row to keep waits for the lock on the seal folder (keep_row)
UNSTABLE = re.compile(r"unstable (.+?): .*")  # test_runner.py: a file that failed beside others and passed alone
# a word of a command that may name a place outside the folder it runs in: `..`, `~`, a backslash, an absolute path (a
# `/` no path character stands before, or one glued to a one-dash option as in `-I/x`)
OUTSIDE = re.compile(r"\.\.|~|\\|(?:^|[^\w.\-/@+%])/|^-[^-/]*/")
FULL_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")  # a full commit id (SHA-1 or SHA-256)
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply",
               "sequencer")  # git paths (M3); `sequencer`: a cherry-pick or revert of several commits (T6)
REPLACEMENT = chr(0xFFFD)  # U+FFFD, what a lossy read makes of bytes that are not UTF-8
CITES_PER_ORDER = 100  # rules file lines one order check reads (check_premise); a later cite is a line not read
MAIN_OWNED = re.compile(r"main-.+\.md|.+-main\.md|.+-decision\.md")  # main notes and decision records
ENTRY = "<python> ~/.claude/scripts/devenv_engine.py"
LAYER_FILE = (".claude", "devenv.local.md")
GRADES = "①②③④"
SETTINGS_FILES = ("settings.json", "settings.local.json")  # rule files, and code by their suffix (G1: code)
TEST_NAME = re.compile(r"test_.*\.py|.+_test\.[^.]+|.+\.(?:test|spec)\.[^.]+")  # G1: a test file by its name
WILDCARD = re.compile(r"[*?\[]")  # a glob part with one of these is not part of the glob's fixed head (G2)
UPGRADE_ENGLISH = "Upgrade basis:"  # the English label of the upgrade line (the Korean one is KO_LABELS "upgrade")
# X4: the English pair of each closing head, as the agent definitions' `## Return` asks for it (tests pin the text)
CLOSING_ENGLISH = {"decisions": "Key decision and why", "better": "Order wrong or better way"}
CODE_SUFFIXES = (".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java",
                 ".rb", ".json", ".toml", ".yml", ".yaml")  # ceiling: a list of suffixes, no content is read
DOC_SUFFIXES = (".md", ".txt", ".rst")
DOC_DIRS = ("docs", "doc")
TEST_DIRS = ("tests", "test", "fixtures", "__tests__")  # a path is a test only under one of these folders
VERDICTS_NEEDED = {"②": 1, "③": 1, "④": 2}
CONNECTORS = ("&&", "||", ";", "|", ">", ">>", "<")
GIT_READ = ("status", "diff", "log", "show", "rev-parse", "ls-files", "ls-tree", "check-ignore")
UV_VALUE_OPTIONS = ("--directory", "--project", "--with", "--python", "-p", "--with-requirements",
                    "--with-editable", "--env-file", "--extra", "--group", "--package", "--index", "--default-index",
                    "--index-url", "--extra-index-url")
PROGRAMS = ("test", "grep", "python", "git")  # and `uv run` before one of them
SIBLING_IMPORT = re.compile(r"^\s*(?:import|from)\s+test_\w+", re.M)
# The Korean line heads and words of the order format (one line each: tests/test_docs.py LEGACY_INPUT_LINES).
KO_LABELS = {"title": "# 발주:", "header": "영역:", "goal": "목표:", "grade_reason": "등급 사유:", "ambiguity": "등급 애매:", "role": "역할:", "write_list": "쓰기 목록:", "tree": "작업 트리:", "prior": "선행:", "inherits": "이어받음:", "closure": "## 종결 조건", "grade": "등급:", "stage": "단계:", "clause": "조항: C-", "after": "## 발주 뒤 변경", "widen": "쓰기 목록 확대:", "decisions": "주요 결정과 이유", "better": "더 나은 길", "raised": "올린 계기:", "upgrade": "상향 근거:", "rule_line": "규칙 문장:", "keep_type": "지키는 유형:", "act_type": "동작 유형:", "lowered": "등급 내림:"}
KO_WORDS = {"light": ("멈춤", "문서 어긋남"), "stages": ("탐색", "계획", "구현", "검증", "운영"), "implementation": "구현", "judged": "판단", "lines": "줄", "rows": "행", "new": "새로 생김", "commit": "커밋", "merge": "합치기", "count": "개", "branch": "브랜치", "inside": "안", "engine_repo": "엔진 저장소 안", "fixed": "고정", "append_violation": "덧붙이기 위반", "gone": "사라짐", "yes": "예", "yes_more": ("네",), "no": "아니오", "and": ("와", "과"), "added": "더한 것:", "raise_adds": {"T1": "구현 뒤 검수 1", "T2": "둘째 판정 1", "T3": "계획부터 다시"}, "whole_c1": "C1은 `--only` 없이 모든 시험 파일을 돌린다. 종결은 `dispatch close`에 `--timeout {timeout}`을 주어 돌린다.", "context_heading": "## 맥락", "decisions_heading": "## 메인 결정", "return_heading": "## 반환 형식", "return_lines": ("첫 줄은 받은 추가 지시 수다.", "종결 조건의 run 행마다 `- C<n>`으로 시작하는 결과 줄을 쓴다.", "마지막 두 줄은 「{decisions}」와 「{better}」로 시작한다.", "수정 패스는 커밋을 고쳐 쓰지 않고 새 커밋을 더한다.")}
# The warning line W4 and the skipped line: grade_warnings prints them, and the Agent gate (hook_agent.py) imports
# these to hand exactly these lines to the model (gradeplan G3 took W1 to W3 out: the order check fails instead).
GRADE_WARNINGS = ("WARNING: Upgrade basis ① is a state transition; grade below ④ (C-49)",)
SKIPPED_WARNING = re.compile(r"WARNING: grade warnings skipped \((?a:\w+)\)")
# gradeplan G5: the grade line of an implementation order, fixed words and numbers only (GRADE_LINE_TEXT); the Agent
# gate hands on a line this pattern matches whole and no other `grade:` line.
GRADE_REASON = r"(?:docs only|tests only|no paths|1 (?:code|gate) path|(?:[2-9]|[1-9][0-9]{1,5}) (?:code|gate) paths)"
NO_GRADE_REASON = r"(?:1 unresolved path|(?:[2-9]|[1-9][0-9]{1,5}) unresolved paths|grade-gates not read|path read error)"
GRADE_LINE_TEXT = "grade: proposed {grade} ({reason}) · header {header}"
GRADE_LINE = re.compile(r"grade: proposed (?:[" + GRADES + r"] \(" + GRADE_REASON + r"\)|unavailable \("
                        + NO_GRADE_REASON + r"\)) · header (?:[" + GRADES + r"]|unavailable)")
# closepre D3 and D4: the two lines the Agent gate also hands on, fixed words with only a branch name of BRANCH_NAME
# or a number in them (BRANCH_WARNING, SEALED_NOTE: the patterns it matches them with)
BRANCH_NAME = r"[A-Za-z0-9._/-]+"
BRANCH_WARNING_TEXT = (f"WARNING: branch {{name}} of the {KO_LABELS['tree'].rstrip(':')} line is not in the write "
                       f"list; a commit or merge on it before the close fails the close")
BRANCH_WARNING = re.compile(re.escape(BRANCH_WARNING_TEXT).replace(re.escape("{name}"), BRANCH_NAME))
# u2b G4: --order-amended takes only text appended under the after-dispatch heading (amended_only); every other change
# of the order is a reseal. The line stays within the gate's cut (hook_agent ADVICE_CHARS) with a five-digit count.
SEALED_NOTE_TEXT = (f"order: note: {{count}} area files sealed as fixed. Close fails on: order change (fix: --reseal; "
                    f"text appended under {KO_LABELS['after']}: --order-amended); changed <name>-* file off the write "
                    f"list; lost or edited {PAIR[0]} or {PAIR[1]} line; new file with no source. Run close --dry-run "
                    f"on the return.")
SEALED_NOTE = re.compile(re.escape(SEALED_NOTE_TEXT).replace(re.escape("{count}"), r"(?a:\d+)"))
REQUIRED = ("title", "header", "goal", "grade_reason", "role", "write_list", "closure")
KINDS = ("run", "files0", "grep0", "verdict", "live", "registry", KO_WORDS["judged"])
ROW = re.compile(r"^- C(\d+) · (" + "|".join(map(re.escape, KINDS)) + r"): (.+) → (.+)$")
ONE_COMMAND = re.compile(r"`([^`]+)`")
RUN_EXPECT = re.compile(r"^(?:exit \d+|OK|OK · Ran >= \d+|\d+" + KO_WORDS["lines"] + r"|\d+|`[^`]+`)$")
ROLE = re.compile(r"^([^·\s]+) · ([^·\s]+) · ([^·\s]+)$")
COUNT_LINE = re.compile(r"^H (\d+) · M \d+ · L \d+\s*$")
TREE_HEAD = re.compile(r"^\((?:worktree `([^`]+)` " + re.escape(KO_WORDS["inside"]) + "|("
                       + re.escape(KO_WORDS["engine_repo"]) + r"))\)\s*")
PATH_ITEM = re.compile(r"^`([^`]+)`(?:\([^()`]*\))?$")
ACTION = "(?:{new}|(?:{commit}|{merge}) \\d+{count})".format(
    **{k: re.escape(KO_WORDS[k]) for k in ("new", "commit", "merge", "count")})
BRANCH_ITEM = re.compile("^" + re.escape(KO_WORDS["branch"]) + r" `[^`]+`\(" + ACTION + r"(?: \+ " + ACTION
                         + r")*\)$")
WORKTREE_ITEM = re.compile(r"^worktree `[^`]+`\(" + re.escape(KO_WORDS["new"]) + r"\)$")
HANGUL_SYLLABLE = "[\uac00-\ud7a3]"
GRADE_TOKEN = re.compile(r"([①②③④]|[1-4])(?![0-9A-Za-z" + HANGUL_SYLLABLE[1:-1] + "])")
RAISED_VERDICT = "*-verdict*.md"
# gradeplan U2: the placeholders `plan` writes into an order template (O15 refuses an order that still holds one).
# Only a `<<...>>` word equal to one of these counts, so an order that writes about `<<` and `>>` is not refused.
PLACEHOLDERS = ("<<title>>", "<<goal>>", "<<clause>>", "<<role-id>>", "<<role-model>>", "<<role-effort>>",
                "<<branch>>", "<<context>>", "<<decisions>>", "<<test-command>>")
PLACEHOLDER_WORD = re.compile(r"<<([^<>\n]*)>>")
PRIOR_MISSING = "{path} does not exist"  # O9: a goal verdict not written yet (a plan template waits for it)
# The live gate: the placeholder plan writes for the row's count (O15 refuses it in a live row only, so an order that
# quotes the word reads as it did before), the row's expectation, the one line a result file holds, and what a refusal
# tells the main session.
LIVE_HOLDER = "<<live-scenarios>>"
LIVE_EXPECT = re.compile(r"green >= (?:([1-9][0-9]{0,5})|" + LIVE_HOLDER + ")")
LIVE_HEAD = re.compile(r"live\s+results?[*_`\s]*[:\uff1a]", re.IGNORECASE)  # anywhere on a line: meant as a result line
LIVE_LINE = re.compile(r"Live result: order (.+?) · commit ([0-9a-f]{40}|[0-9a-f]{64}) · green (0|[1-9][0-9]{0,5})"
                       r" · red (0|[1-9][0-9]{0,5}) · unrun (0|[1-9][0-9]{0,5})")
LIVE_TEMPLATE = ("Live result: order {name} · commit <git rev-parse HEAD of the tree that ran> · green <n> · red <n> · "
                 "unrun <n>")
LIVE_AGAIN = "run every scenario again at the tip and record the new result"
LIVE_WAY_OUT = ("to leave out a scenario that cannot run: lower the count of the live row, dispatch order --reseal "
                "<reason>, put a new commit on top of the sealed tip (never a rewritten one), run every scenario left "
                "there and record it, and have the lane write the return again")
LIVE_LEDGER = "live.jsonl"  # beside the seals: one JSON line per live result, only ever appended (live_record)
LIVE_COPIES = "live"  # beside the seals: the folder of the result files' copies
# `close --triage` (triage_check): the user layer's line that opens it, a value's places and H numbers, the classes an
# H may go to the backlog with unasked, any spelling of the word `class:` and of the two fields that keep a class beside
# them from being light, the quotation marks a field is not read in, and a debt line as `records debt` writes it.
TRIAGE_KEY = "judge-triage"
TRIAGE_WRITE = f"echo '{TRIAGE_KEY}: on' >> ~/.claude/devenv.local.md"  # what the Bash guard must refuse (triage_shut)
TRIAGE_TO = re.compile(r"TD-[0-9]{1,6}|[0-9a-f]{7,64}")
TRIAGE_IDS = re.compile(r"H([1-9][0-9]{0,3})(?:-H([1-9][0-9]{0,3})|/(stall|doc))?")
TRIAGE_LIGHT = ("stall", "doc mismatch", *KO_WORDS["light"])
TRIAGE_CLASS = re.compile(r"(?<![A-Za-z0-9])class[\s*_`\"']*[:\uff1a=]", re.IGNORECASE)
TRIAGE_BESIDE = re.compile(r"(?<![A-Za-z0-9])(?:regress|quote)(?:[^\w\n]|_)*[:\uff1a=]", re.IGNORECASE)
TRIAGE_QUOTES = ("``", '""', "''", "\u201c\u201d", "\u2018\u2019", "\u300c\u300d", "\u300e\u300f", "\u00ab\u00bb")
TRIAGE_IMPACTS = ("medium", "low")
DEBT_LINE = re.compile(r"\s*[-*]\s+\[([ xX])\]\s+\*\*TD-([0-9]+)\*\*: ?(.*)")
DEBT_TAIL = re.compile("(.*) \u2014 Impact: ([^·]*) · Source: ([^·]*) · Created: [0-9-]{10}\\s*")


class Stop(Exception):
    """A configuration or file error: exit 3 with the reason."""


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_dispatch_check_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def label(key: str) -> str:
    """A label as reasons name it: the line head without its colon."""
    return KO_LABELS[key].rstrip(":")


def git_env() -> dict:
    """The environment of every git call of the engine (Q4): replacement objects (`refs/replace`) are not used, so
    a commit id reads as the commit it names from the seal through the close and the merge."""
    return dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")


def git_quiet(top: Path, *args) -> int:
    try:
        return subprocess.run(["git", "-C", str(top), *args], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=60, env=git_env()).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 127


def improve_layer_ok(top, *paths) -> bool:
    """True when `<top>/.claude/devenv.local.md` is a file and git ignores it and every path given (absolute, or
    relative to top). Records of the improve layer are written only where this holds."""
    top = Path(top)
    layer = top.joinpath(*LAYER_FILE)
    if not layer.is_file():
        return False
    return all(git_quiet(top, "check-ignore", "-q", "--", str(p)) == 0 for p in (layer, *paths))


def visible(lines):
    """(index, line) of the lines outside ``` fences."""
    fenced = False
    for n, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            yield n, line


def split_outside(text: str, sep: str) -> list:
    """`text` split on `sep` where it is not inside backticks."""
    parts, cur, inside, i = [], [], False, 0
    while i < len(text):
        if text[i] == "`":
            inside = not inside
        if not inside and text.startswith(sep, i):
            parts.append("".join(cur))
            cur, i = [], i + len(sep)
            continue
        cur.append(text[i])
        i += 1
    return parts + ["".join(cur)]


class Order:
    """One order file read for the checks."""

    def __init__(self, path: Path, home, raw: bytes | None = None):
        """`raw`: the order's bytes, read from memory and not from `path` (gradeplan U2: `plan` checks a template
        before it writes it; the path is where the order would stand)."""
        self.path, self.home = path, home
        try:  # the bytes checked (G3: the seal records these bytes or nothing); the text read as read_text reads it
            self.raw = path.read_bytes() if raw is None else raw
            self.text = self.raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except (OSError, UnicodeDecodeError) as exc:
            raise Stop(f"order: cannot read {path} ({type(exc).__name__})")
        self.proposal, self.gate_notes = None, []  # G1: (proposed grade or None, reason); G2: notes of the gates
        self.env = []  # U2: failure lines of the area and the setup (goal verdicts, layer, registry, structure gate)
        self.held = None  # O9: (goal verdict, its H, the failure line) when the latest round has H left (check_prior)
        self.lines = self.text.splitlines()
        rules = load_sibling("rules_layer")
        found = rules.describe_paths(path.parent, home, main_worktree=True)
        problem = rules.strict_problem(found, path.parent, key="records_root", main_worktree=True)
        if problem:
            raise Stop(f"order: records_root does not resolve for {path}: {problem}")
        self.top = Path(found["toplevel"]).resolve()
        self.records_rel = found["values"]["records_root"][0]
        self.improve_rel = found["values"]["improve_root"][0]
        self.records = self.top / self.records_rel
        self.improve = self.top / self.improve_rel
        self.name = path.name[:-len(ORDER_SUFFIX)] if path.name.endswith(ORDER_SUFFIX) else None
        self.heads = {}
        for _, line in visible(self.lines):
            for key, head in KO_LABELS.items():
                if key != "closure" and line.startswith(head):
                    self.heads.setdefault(key, []).append(line[len(head):].strip())
        self.rows, self.closure = [], False
        section = False
        for _, line in visible(self.lines):
            if line.startswith("## "):
                section = line.strip() == KO_LABELS["closure"]
                self.closure = self.closure or section
                continue
            if section and line.startswith("- "):
                self.rows.append(line.rstrip())
        self.area = self.grade = self.stage = None

    def value(self, key):
        found = self.heads.get(key, [])
        return found[0] if len(found) == 1 else None


def check_required(o: Order, out: list):
    if o.name is None:
        out.append(f"order: file name must end with {ORDER_SUFFIX}")
    elif o.name.endswith(RESERVED_ENDINGS):
        out.append(f"order: order name {o.name} ends with one of {', '.join(RESERVED_ENDINGS)} (reserved for "
                   f"verdicts and main notes)")
    if o.name is not None and o.name.startswith(MAIN_NOTE_PREFIX):
        out.append(f"order: order name {o.name} starts with {MAIN_NOTE_PREFIX} (reserved for main notes "
                   f"{MAIN_NOTE_PREFIX}<order>.md)")
    if not o.lines or not o.lines[0].startswith(KO_LABELS["title"]):
        out.append(f"order: missing line {label('title')}")
    for key in REQUIRED[1:-1]:
        count = len(o.heads.get(key, []))
        if count == 0:
            out.append(f"order: missing line {label(key)}")
        elif count > 1:
            out.append(f"order: line {label(key)} appears {count} times")
    if not o.closure:
        out.append(f"order: missing line {KO_LABELS['closure']}")
    elif not o.rows:
        out.append(f"order: {KO_LABELS['closure']} has no - C<n> rows")
    goal = o.value("goal")
    if goal is not None and KO_LABELS["clause"] not in goal:
        out.append(f"order: missing line {label('goal')} ({KO_LABELS['clause']})")
    role = o.value("role")
    if role is not None and not ROLE.match(role):
        out.append('order: role line must be "<id> · <model> · <effort>"')


def check_header(o: Order, out: list):
    header = o.value("header")
    if header is None:
        return
    parts = header.split(" · ")
    shape = (f'order: header line must be "{KO_LABELS["header"]} <area> · {KO_LABELS["grade"]} <grade> · '
             f'{KO_LABELS["stage"]} <stage>"')
    if len(parts) != 3 or not parts[1].startswith(KO_LABELS["grade"]) or not parts[2].startswith(KO_LABELS["stage"]):
        out.append(shape)
        return
    area, grade = parts[0].strip(), parts[1][len(KO_LABELS["grade"]):].strip()
    stage = parts[2][len(KO_LABELS["stage"]):].strip()
    if grade not in tuple(GRADES):
        out.append(f"order: grade must be one of {GRADES}")
    if stage not in KO_WORDS["stages"]:
        out.append(f"order: stage must be one of {', '.join(KO_WORDS['stages'])}")
    if not load_sibling("records").AREA_RE.fullmatch(area):
        out.append(f"order: area {area!r} is not [a-z][a-z0-9_-]{{0,39}}")
        return
    o.area = o.records / area
    o.grade = grade if grade in tuple(GRADES) else None
    o.stage = stage if stage in KO_WORDS["stages"] else None
    state = o.improve / "state"
    if o.area.resolve() == state.resolve() or state.resolve() in o.area.resolve().parents:
        out.append(f"order: area folder {o.area} is the state folder of improve_root")
    elif not o.area.is_dir():
        out.append(f"order: area folder {o.area} does not exist")
    elif o.path.resolve().parent != o.area.resolve():
        out.append("order: order is not in its area folder")


def tree_of(o: Order):
    """The tree the tree line names (its first backticked text, one path without spaces), '' when the line names
    none, None without the line."""
    line = o.value("tree")
    if line is None:
        return None
    m = re.search(r"`([^`]+)`", line)
    return m.group(1).rstrip("/") if m and not re.search(r"\s", m.group(1)) else ""


def program_problem(tokens: list) -> str | None:
    """Why the command's program is not allowed, or None."""
    if not tokens:
        return "the command is empty"
    if tokens[0] == "cd":
        return "cd is not allowed (the row runs in the toplevel; name the tree in the command)"
    if tokens[0] in ("bash", "sh", "zsh") and "-c" in tokens[1:2]:
        return f"{tokens[0]} -c is not allowed"
    if tokens[0] == "uv":
        if tokens[1:2] != ["run"]:
            return f"uv {tokens[1] if len(tokens) > 1 else ''} is not allowed (only uv run)".replace("  ", " ")
        i = 2
        while i < len(tokens) and tokens[i].startswith("-"):
            i += 2 if tokens[i] in UV_VALUE_OPTIONS else 1
        tokens = tokens[i:]
        if not tokens:
            return "uv run names no program"
    if tokens[0] not in PROGRAMS:
        return f"program {tokens[0]} is not allowed (allowed: {', '.join(PROGRAMS)}, uv run)"
    if tokens[0] == "git":
        i = 1
        while i < len(tokens) and tokens[i].startswith("-"):
            if tokens[i] == "-C" and i + 1 < len(tokens):
                i += 2
            elif tokens[i] == "--no-pager":
                i += 1
            else:
                return f"git option {tokens[i]} is not allowed (only -C <dir> and --no-pager)"
        sub, rest = (tokens[i], tokens[i + 1:]) if i < len(tokens) else ("", [])
        if sub == "branch":
            if rest != ["--show-current"]:
                return "git branch is allowed only as branch --show-current"
        elif sub not in GIT_READ:
            return f"git {sub} is not allowed (read subcommands: {', '.join(GIT_READ)}, branch --show-current)"
        if any(t.startswith("--output") for t in rest):
            return "git --output writes a file"
    if "discover" in tokens and ("-t" in tokens or any(t.startswith("--top-level-directory") for t in tokens)):
        return "unittest discover -t is not allowed"
    return None


def check_command(o: Order, n: str, body: str, tree, out: list):
    m = re.fullmatch(r"`([^`]+)`", body.strip())
    if not m:
        out.append(f"order: C{n}: text outside the backticks (one command in one pair of backticks)")
        return
    try:
        tokens = shlex.split(m.group(1))
    except ValueError as exc:
        out.append(f"order: C{n}: the command does not split like a shell line ({exc})")
        return
    bad = [t for t in tokens if t in CONNECTORS]
    if bad:
        out.append(f"order: C{n}: shell connector {bad[0]} (no shell runs the row; the check stops connectors "
                   f"only)")
    why = program_problem(tokens)
    if why:
        out.append(f"order: C{n}: {why}")
    if tree is not None and tree:
        named = any(t == tree or t.startswith(tree + "/") or t.split("=", 1)[-1] in (tree,)
                    or t.split("=", 1)[-1].startswith(tree + "/") for t in tokens)
        paths = [t for t in tokens if "/" in t or t.endswith(".md")]
        records = PurePosixPath(o.records_rel).as_posix().rstrip("/") + "/"
        if not named and not (paths and all(p.startswith(records) for p in paths)):
            out.append(f"order: C{n}: the command does not name the tree {tree} (the row runs in the toplevel "
                       f"{o.top})")
    base = o.top
    if "--directory" in tokens[:-1]:
        base = o.top / tokens[tokens.index("--directory") + 1]
    for t in tokens:
        mm = re.fullmatch(r"tests\.(test_\w+)(?:\..*)?", t)
        if not mm:
            continue
        module = base / "tests" / f"{mm.group(1)}.py"
        try:
            text = module.read_text(encoding="utf-8") if module.is_file() else ""
        except (OSError, UnicodeDecodeError):
            text = ""
        if SIBLING_IMPORT.search(text):
            out.append(f"order: C{n}: tests.{mm.group(1)} imports a sibling test module; write "
                       f"discover -s tests -p {mm.group(1)}.py")


def verdict_paths(o: Order) -> dict:
    """{'first' | 'judge': absolute path} of the verdict files an order of this grade may name."""
    if o.area is None or o.name is None:
        return {}
    out = {"first": o.area / f"{o.name}-verdict.md"}
    if o.grade == "④":
        out["judge"] = o.area / f"{o.name}-judge-verdict.md"
    return out


def under_top(o: Order, text: str) -> Path:
    p = Path(text).expanduser()
    return p if p.is_absolute() else o.top / p


def check_rows(o: Order, out: list):
    tree = tree_of(o)
    if tree == "":
        out.append(f"order: line {label('tree')} names no path in backticks")
    seen, verdicts, judged, lives = set(), set(), 0, 0
    allowed = verdict_paths(o)
    for row in o.rows:
        m = ROW.match(row)
        if not m:
            out.append(f"order: closure row \"{row[:60]}\" is not \"- C<n> · <kind>: <body> → <expectation>\" "
                       f"(kinds: {', '.join(KINDS)})")
            continue
        n, kind, body, expect = m.group(1), m.group(2), m.group(3).strip(), m.group(4).strip()
        if n in seen:
            out.append(f"order: C{n}: number used twice")
        seen.add(n)
        if kind in ("run", "grep0"):
            check_command(o, n, body, tree, out)
            if kind == "grep0" and expect != "0" + KO_WORDS["lines"]:
                out.append(f"order: C{n}: grep0 expects 0{KO_WORDS['lines']}")
            if kind == "run" and not RUN_EXPECT.match(expect):
                out.append(f"order: C{n}: expectation \"{expect}\" is not one of exit <n>, OK, OK · Ran >= <n>, "
                           f"<n>{KO_WORDS['lines']}, <n>, `<text>`")
        elif kind == "files0":
            if not re.fullmatch(r"(?:`[^`]+`\s*)+", body) or expect != "0":
                out.append(f"order: C{n}: files0 is backticked paths and the expectation 0")
        elif kind == "verdict":
            pm = re.match(r"`([^`]+)`", body)
            if expect != "H 0":
                out.append(f"order: C{n}: verdict expects H 0")
            if not pm:
                out.append(f"order: C{n}: verdict names no path in backticks")
                continue
            path = under_top(o, pm.group(1))
            if path.name.startswith(MAIN_NOTE_PREFIX):
                out.append(f"order: C{n}: {path.name} is a main note ({MAIN_NOTE_PREFIX}*.md), not a verdict")
            elif not any(path.resolve() == p.resolve() for p in allowed.values()):
                shown = " or ".join(str(p.relative_to(o.top)) if o.top in p.parents else str(p)
                                    for p in allowed.values()) or f"<area>/{o.name}-verdict.md"
                out.append(f"order: C{n}: verdict path must be {shown}")
            else:
                verdicts.add(path.resolve())
        elif kind == "live":
            lives += 1
            bm = ONE_COMMAND.fullmatch(body)
            if not bm or bm.group(1) not in branches_of(fragments(o)):
                out.append(f"order: C{n}: live names one branch in backticks, a branch item of the write list")
            if not LIVE_EXPECT.fullmatch(expect):
                out.append(f"order: C{n}: live expects green >= <n>, the number of all scenarios (1 or more)")
            if lives == 2:
                out.append(f"order: C{n}: a second live row; an order takes one")
        elif kind == "registry":
            if len(re.findall(r"`[^`]+`", body)) < 2 or not re.fullmatch(r"\d+" + KO_WORDS["rows"], expect):
                out.append(f"order: C{n}: registry names the file and the row head in backticks and expects "
                           f"<n>{KO_WORDS['rows']}")
        else:
            judged += 1
    if o.grade == "①" and judged:
        out.append(f"order: grade ① takes no {KO_WORDS['judged']} rows, found {judged}")
    if o.stage == KO_WORDS["implementation"] and o.grade in VERDICTS_NEEDED and len(verdicts) < VERDICTS_NEEDED[o.grade]:
        need = VERDICTS_NEEDED[o.grade]
        out.append(f"order: grade {o.grade} implementation needs {need} verdict row{'s' if need > 1 else ''}, found "
                   f"{len(verdicts)}")


def latest(path: Path):
    """The latest file of a verdict family (`x.md`, `x.r2.md`, ...: the largest N, the plain file being 1)."""
    stem = re.sub(r"(?:\.r\d+)?\.md$", "", path.name)
    best, best_n = None, 0
    if path.parent.is_dir():
        for p in path.parent.iterdir():
            m = re.fullmatch(re.escape(stem) + r"(?:\.r(\d+))?\.md", p.name)
            if m and p.is_file() and int(m.group(1) or 1) > best_n:
                best, best_n = p, int(m.group(1) or 1)
    return best


def sealed_files(o: Order) -> dict:
    """The files of the baseline entry of `o`'s own seal, {} without one that can be read for its area."""
    seal = read_seal(seal_dir(o) / f"{o.name}.json") if o.name is not None and o.area is not None else None
    if not isinstance(seal, dict) or seal.get("area") != str(o.area):
        return {}
    files = baseline(seal)[0].get("files")
    return files if isinstance(files, dict) else {}


def ledger_match(o: Order, last: Path) -> tuple:
    """(None or why not, row, sha256) of the verdict file `last` against the round ledger: its bytes must be the last
    round recorded under its key (the largest round, the later row on a tie), so removing or changing a later round
    fails. The sha256 is there without a ledger that can be read too, None when the file itself cannot be read."""
    rr, digest = load_sibling("review_rounds"), None
    try:
        digest = hashlib.sha256(last.read_bytes()).hexdigest()  # first: the close may take it without the ledger
        top, state = rr.state_location(o.path.parent, o.home)
        rows = rr.read_rows(state / rr.LEDGER_NAME, top)
    except Exception as exc:  # review_rounds.Stop or an OS error: an unreadable ledger confirms nothing
        return f"the round ledger cannot be read ({type(exc).__name__}: {exc})", None, digest
    family = [r for r in rows if r[0] == rr.key_of(last)]
    if not any(r[5] == digest for r in family):
        return (f"not recorded in review-rounds.tsv; run review record {o.top} {shown(o, last)} after the verdict's "
                f"last byte"), None, digest
    top_row = max(enumerate(family), key=lambda pair: (pair[1][1], pair[0]))[1]
    if top_row[5] != digest:
        return (f"the ledger's last round {top_row[1]} is another file (a later verdict was removed or changed)",
                top_row, digest)
    return None, top_row, digest


def prior_problem(o: Order, seen: tuple = (), grade=None, closing=False, sealed=None) -> str | None:
    """O9 for this order: None, or the reason. `grade` is the header grade of the order being checked, kept along the
    inherits chain (G4); `closing` is the closing check, which keeps the round cap rule at grade ④; `sealed`, for the
    closing check, is sealed_files of the order it closes, kept along the chain too."""
    grade = o.grade if grade is None else grade
    inherits = o.value("inherits")
    if inherits is not None:
        parent = inherits.strip().strip("`").strip()
        if not parent or "/" in parent or parent.startswith(".") or Path(parent).is_absolute():
            return (f"{label('inherits')} {parent}: names an order of the same area by its name alone (`<name>` of "
                    f"`<area>/<name>{ORDER_SUFFIX}`)")
        where = (o.area or o.path.parent) / f"{parent}{ORDER_SUFFIX}"
        chain = seen + (o.name,)
        if parent in chain:
            return f"{label('inherits')} {parent}: the chain loops ({' -> '.join(chain + (parent,))})"
        if not parent or not where.is_file():
            return f"{label('inherits')} {parent}: no order {where}"
        try:
            up = Order(where, o.home)
        except Stop as exc:
            return f"{label('inherits')} {parent}: {exc}"
        up.area = o.area
        why = prior_problem(up, chain, grade, closing, sealed)
        return f"{label('inherits')} {parent}: {why}" if why else None
    found = [p for p in re.findall(r"`([^`]+)`", o.value("prior") or "")
             if GOAL_VERDICT.fullmatch(Path(p).name) and not Path(p).name.startswith(MAIN_NOTE_PREFIX)]
    if not found:
        return f"no goal review verdict in {label('prior')}"
    for text in found:
        path = under_top(o, text)
        if o.area is None or path.parent.resolve() != o.area.resolve():
            return f"{text} is not in the area folder {o.area if o.area is not None else '(no area)'}"
        last = latest(path)
        if last is None:
            return PRIOR_MISSING.format(path=text)
        try:
            lines = last.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            return f"{last} cannot be read ({type(exc).__name__})"
        m = COUNT_LINE.match(lines[1]) if len(lines) > 1 else None
        shown = last.relative_to(o.top) if o.top in last.parents else last
        if m is None:
            return f'{shown} line 2 is not "H n · M n · L n"'
        if m.group(1) != "0":
            why = held_problem(o, last, grade, closing)
            if why:
                o.held = (shown, m.group(1))  # check_prior adds the failure line
                return f"{shown} line 2 says H {m.group(1)} ({why})"
            continue
        why, _, digest = ledger_match(o, last)
        entry = (sealed or {}).get(str(o.area / last.name))
        if why and not (digest and isinstance(entry, dict) and entry.get("sha") == digest):
            return f"{shown}: {why}"
    return None


def held_problem(o: Order, last: Path, grade, closing) -> str | None:
    """G4: None when the goal verdict `last` with H left may stand for an order of `grade`, else why. Grade ④ is
    sealed (and resealed) only on H 0; its closing check keeps the round cap rule it was sealed under (cap_problem).
    Grade ③, at the seal and the close alike: a main note and the ledger's record of `last`, with no round cap."""
    if grade == "④" and not closing:
        return "grade ④ is sealed only on a goal review whose latest round says H 0"
    if grade == "④":
        why = cap_problem(o, last)
        return f"not closed at the round cap: {why}" if why else None
    why = cap_problem(o, last, cap=False)
    return f"not taken by a main note: {why}" if why else None


def cap_problem(o: Order, last: Path, cap=True) -> str | None:
    """None when the round cap closed the goal verdict `last` (H above 0): the area holds `main-<order>.md` of its
    order, and the round ledger holds `last`'s bytes under its key with at least as many rounds as the cap. With
    `cap` False the number of rounds is not read (G4, grade ③); the note's content is never read."""
    note = o.area / f"{MAIN_NOTE_PREFIX}{GOAL_VERDICT.fullmatch(last.name).group(1)}.md"
    if not note.is_file():
        return f"no main note {note.name} in the area"
    rr = load_sibling("review_rounds")
    key = rr.key_of(last)
    try:
        top, state = rr.state_location(o.path.parent, o.home)
        rows = [r for r in rr.read_rows(state / rr.LEDGER_NAME, top) if r[0] == key]
        rounds = rr.rounds_cap(*rr.layer_files(o.path.parent, o.home), o.path.parent)[0] if cap else 0
        digest = hashlib.sha256(last.read_bytes()).hexdigest()
    except Exception as exc:  # review_rounds.Stop or an OS error: a ledger that cannot be read closes nothing
        return f"the round ledger cannot be read ({type(exc).__name__}: {exc})"
    if not any(r[5] == digest for r in rows):
        return f"{last.name} is not recorded under key {key} in the round ledger"
    if len(rows) < rounds:
        return f"the round ledger holds {len(rows)} of {rounds} rounds of {key}"
    return None


def check_prior(o: Order, out: list, closing=False):
    if o.stage != KO_WORDS["implementation"] or o.grade not in ("③", "④"):
        return
    why = prior_problem(o, closing=closing, sealed=sealed_files(o) if closing else None)
    if why:
        out.append(f"order: {why}")
        if o.held:
            o.held += (out[-1],)


def check_write_list(o: Order, out: list) -> bool:
    """O10; True when the write list holds the return file."""
    line = o.value("write_list")
    if line is None:
        return False
    found = False
    ret = (o.area / f"{o.name}{RETURN_SUFFIX}") if o.area is not None and o.name else None
    for fragment in split_outside(line, ";"):
        fragment = fragment.strip()
        head = TREE_HEAD.match(fragment)
        tree = head.group(1) if head else None
        if head:
            fragment = fragment[head.end():]
            try:  # F5: a tree head that cannot be resolved (`~` of no user) is a failure naming it
                tree_path(o, tree or ".")
            except RESOLVE_ERRORS as exc:
                out.append(f"order: write list tree {one_line(tree)} cannot be resolved ({type(exc).__name__})")
        for item in (x.strip() for x in split_outside(fragment, " · ")):
            path = PATH_ITEM.match(item)
            if not (path or BRANCH_ITEM.match(item) or WORKTREE_ITEM.match(item)):
                out.append(f"order: write list item \"{item[:60]}\" is outside the grammar")
                continue
            if path and ret is not None:
                try:
                    p = Path(path.group(1)).expanduser()
                    hit = (p.is_absolute() and p.resolve() == ret.resolve()) or \
                        (not p.is_absolute() and tree is None and (o.top / p).resolve() == ret.resolve())
                except RESOLVE_ERRORS as exc:
                    out.append(f"order: write list item {one_line(path.group(1))} cannot be resolved "
                               f"({type(exc).__name__})")
                    continue
                found = found or hit
    if ret is not None and not found:
        out.append(f"order: write list lacks the return file {ret.relative_to(o.top) if o.top in ret.parents else ret}")
    return ret is not None and found


def check_return_heads(o: Order, out: list):
    """closepre D2 (`order` only): the order text, anywhere in it, holds both closing labels the close asks the return
    for (X4), so the lane is told to write them."""
    missing = [KO_LABELS[k] for k in ("decisions", "better") if KO_LABELS[k] not in o.text]
    if missing:
        # the step comes first, so the Agent gate's cut of each line to 200 characters keeps it
        out.append(f"order: the order text lacks {' and '.join(missing)}; ask for them in the return format: the "
                   f"return needs lines that start with {KO_LABELS['decisions']} and {KO_LABELS['better']}, each or "
                   f"its English head in the definitions ({CLOSING_ENGLISH['decisions']}, "
                   f"{CLOSING_ENGLISH['better']}), and the close fails without them")


def check_layer(o: Order, out: list):
    improve = o.improve.resolve()
    order = o.path.resolve()
    if improve not in order.parents:
        return
    layer = o.top.joinpath(*LAYER_FILE)
    for path in (layer, order):
        if not improve_layer_ok(o.top, path):
            out.append(f"order: improve layer is not ignored here ({path}); do not write records, tell the user")
            return


def registry_heads(area: Path) -> set:
    """The first cells of the area registry's rows (backticks dropped)."""
    try:
        text = (area / REGISTRY).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    heads = set()
    for line in text.splitlines():
        if line.startswith("|"):
            cells = line.strip().strip("|").split("|")
            heads.add(cells[0].strip().strip("`").strip())
    return heads


def closed_without_row(seal: Path, area: Path) -> list:
    """Names of the orders of `area` with a closed marker in `seal` that is not undone (undo_close) and no registry
    row."""
    if not seal.is_dir():
        return []
    heads = registry_heads(area)
    names = sorted(p.name[:-len(".closed")] for p in seal.iterdir()
                   if p.name.endswith(".closed") and "undone" not in marker_of(p))
    return [n for n in names if (area / f"{n}{ORDER_SUFFIX}").is_file()
            and n not in heads and f"{n}-order" not in heads]


def report_name(cell: str) -> str:
    """The order name a registry row's first cell names: backticks, a `.md` ending and an `-order` ending dropped."""
    name = cell.strip().strip("`").strip()
    name = name[:-len(".md")] if name.endswith(".md") else name
    return name[:-len("-order")] if name.endswith("-order") else name


def completed_unclosed(seal: Path, area: Path) -> list:
    """Names of the orders sealed for `area` (a seal there whose area is this one, or that cannot be read while the
    order is in the area) with a Completed registry row but no closed marker, or an abandoned one."""
    try:
        text = (area / REGISTRY).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    found = []
    for line in text.splitlines():
        cells = line.strip().strip("|").split("|") if line.startswith("|") else []
        if len(cells) < 2 or not cells[1].strip().startswith("Completed"):
            continue
        name = report_name(cells[0])
        path = seal / f"{name}.json" if name and "/" not in name else None
        if path is None or not path.is_file() or name in found:
            continue
        data = read_seal(path)
        ours = (Path(data.get("area", "")).resolve() == area.resolve() if isinstance(data, dict)
                else (area / f"{name}{ORDER_SUFFIX}").is_file())
        marker = seal / f"{name}.closed"
        if ours and (not marker.exists() or marker_of(marker).get("abandoned")):
            found.append(name)
    return found


def check_registry(o: Order, out: list):
    if o.area is None or not o.area.is_dir():
        return
    for name in closed_without_row(o.improve.joinpath(*SEAL_PARTS), o.area):
        out.append(f"order: {name} closed without a registry row; write it first")
    for name in completed_unclosed(o.improve.joinpath(*SEAL_PARTS), o.area):
        out.append(f"order: {name} has a Completed registry row but no closed marker; close it, or abandon it and "
                   f"write Superseded")


def header_lines(o: Order):
    """The lines above the first `## ` heading, outside ``` fences, read as a label line: NFC, `**` and `__` emphasis
    dropped, the full-width colon made a colon, a `- `, `* ` or `+ ` list marker (and indentation) removed."""
    for _, line in visible(o.lines):
        if line.startswith("## "):
            return
        text = re.sub(r"\*\*|__", "", unicodedata.normalize("NFC", line).replace("\uff1a", ":")).strip()
        yield re.sub(r"^(?:[-*+]\s+)+", "", text)


def line_after(line: str, head: str):
    """The text after the label `head` (a line head with its colon; spaces before the colon allowed) on a line read by
    header_lines, or None when the line does not carry that label."""
    m = re.match(re.escape(head.rstrip(":")) + r"\s*:\s*(.*)$", line)
    return m.group(1).strip() if m else None


LINE_BREAKERS = ("Cc", "Cf", "Zl", "Zp")  # control and format characters, line and paragraph separators


def one_line(text) -> str:
    """`text` for one output line: control and format characters and line separators written as escapes, so text
    from a file or an argument never starts another line or hides itself."""
    return "".join(c.encode("unicode_escape").decode("ascii") if unicodedata.category(c) in LINE_BREAKERS else c
                   for c in str(text))


def check_raised_by(o: Order, out: list):
    """O14: the raised-by line is optional, appears once, and names a code, an evidence file of the area and the pair."""
    head, name = KO_LABELS["raised"], label("raised")
    lines = [r for r in (line_after(ln, head) for ln in header_lines(o)) if r is not None]
    if not lines:
        return
    if len(lines) > 1:
        out.append(f"order: line {name} appears {len(lines)} times")
        return
    adds = KO_WORDS["raise_adds"]
    parts = [x.strip() for x in split_outside(lines[0], " · ")]
    shape = (f'order: line {name} must be "<{"|".join(adds)}> · <evidence path> · {KO_WORDS["added"]} <value>" '
             f'(T1 {adds["T1"]}, T2 {adds["T2"]}, T3 {adds["T3"]})')
    if len(parts) != 3 or parts[0] not in adds or not parts[2].startswith(KO_WORDS["added"]):
        out.append(shape)
        return
    value = parts[2][len(KO_WORDS["added"]):].strip()
    if not re.fullmatch(re.escape(adds[parts[0]]) + r"(?:\s*\([^()]*\))?", value):
        out.append(f"order: line {name}: {parts[0]} adds {adds[parts[0]]}, not \"{value}\"")
    text = parts[1].strip("`").strip()
    area = Path(os.path.normpath(o.area or o.path.parent))
    if not text or Path(text).is_absolute():
        out.append(f"order: line {name}: the evidence path is relative to the repository root ({o.top})")
        return
    written = Path(os.path.normpath(o.top / text))  # the path as written: its folder and name are judged as written
    base = written.name
    if written.parent != area or base.startswith(MAIN_NOTE_PREFIX) or not (
            base.endswith(RETURN_SUFFIX) or fnmatch.fnmatch(base, RAISED_VERDICT)):
        out.append(f"order: line {name}: {text} is not a return or verdict file directly in the area folder "
                   f"{area.name} (<name>{RETURN_SUFFIX} or <name>-verdict*.md)")
        return
    try:  # a link must lead to a file of the area folder too; a loop or an unreadable link is a failure
        followed = written.resolve().parent == area.resolve()
        exists = written.is_file()
    except (OSError, RuntimeError):
        followed, exists = False, False
    except ValueError as exc:  # a NUL in the path: no file has that name
        out.append(f"order: line {name}: {one_line(text)} is not a path ({type(exc).__name__})")
        return
    if not followed:
        out.append(f"order: line {name}: {text} is a link that does not lead to a file in the area folder "
                   f"{area.name}")
    elif not exists:
        out.append(f"order: line {name}: {text} does not exist")


# --- the proposed grade (G1 to G3, G5) and the warning W4 (never a failure) ------------------------------
PLACEHOLDER = re.compile(r"<[^<>/]*>")  # a placeholder left in a path, such as `<ROOT>`
BRANCH_ANY = re.compile("^" + re.escape(KO_WORDS["branch"]) + r" `([^`]+)`\((.*)\)$")
WORKTREE_ANY = re.compile(r"^worktree `([^`]+)`")
RESOLVE_ERRORS = (RuntimeError, OSError, ValueError)  # `~` of no user, a NUL, a link loop: the item cannot be resolved


def item_text(item: str):
    """The path a write list item names, as the close reads it (list_items): a backticked path with an optional memo,
    or a bare path of a widening line; None for a branch item, a worktree item or no path."""
    if BRANCH_ANY.match(item) or WORKTREE_ANY.match(item):
        return None
    m = PATH_ITEM.match(item) or PATH_ITEM.match(f"`{item}`")
    return m.group(1) if m else None


def item_places(o: Order, tree: str, text: str) -> tuple:
    """(tree path, path relative to it or None, full path) of the path `text` of a fragment of `tree` (`.` the engine
    repository), the one reading of an item the close (list_items) and the grade (grade_paths) share: a relative path
    is relative to the tree; an absolute or `~` path is resolved and taken relative to the tree when it is under it,
    else it names no path of that tree (None). The tree is read as the seal reads it (tree_path). Raises one of
    RESOLVE_ERRORS when the item cannot be resolved."""
    where = tree_path(o, tree)
    path = Path(text).expanduser()
    if not path.is_absolute():
        return where, text, Path(os.path.normpath(where / text))
    full = path.resolve()
    try:
        return where, full.relative_to(where).as_posix() + ("/" if text.endswith("/") else ""), full
    except ValueError:
        return where, None, full


def named_trees(o: Order, frags) -> list:
    """The trees the order names, as paths (tree_path): the engine repository, each fragment's tree head, the tree
    line's tree and each worktree item. A tree head that cannot be resolved names no tree (its items fail)."""
    texts = ["."] + [t for t, _ in frags] + ([tree_of(o)] if tree_of(o) else [])
    texts += [w.group(1) for _, items in frags for w in map(WORKTREE_ANY.match, items) if w]
    out = []
    for text in texts:
        try:
            where = tree_path(o, text)
        except RESOLVE_ERRORS:
            continue
        if where not in out:
            out.append(where)
    return out


def path_class(rel: str, folder: bool) -> dict:
    """The facts G1 reads from a path (no file content): test (under a TEST_DIRS folder), code (a CODE_SUFFIXES
    suffix), document, rule document. A folder is a test under a TEST_DIRS folder, a document under a DOC_DIRS folder
    or a rules folder, else neither."""
    parts = PurePosixPath(rel).parts
    name = parts[-1] if parts else ""
    dirs = parts if folder else parts[:-1]
    suffix = PurePosixPath(name).suffix
    test = any(d in TEST_DIRS for d in dirs)
    if folder:
        rule = name in ("rules", "agents", "commands") or "rules" in parts
        doc = bool(parts) and parts[0] in DOC_DIRS or rule
        code = False
    else:
        rule = name in SETTINGS_FILES or (suffix == ".md" and (
            name.startswith("CLAUDE") or name == "SKILL.md" or "rules" in dirs
            or (dirs and dirs[-1] in ("agents", "commands"))))
        doc = suffix in DOC_SUFFIXES
        code = suffix in CODE_SUFFIXES
    return {"test": test, "code": code and not test, "doc": doc or rule, "rule": rule, "name": name}


def gate_match(pattern: list, parts: list) -> bool:
    """G2: True when the path parts match the glob parts: `*`, `?` and `[...]` stay within one part, `**` stands for
    any number of parts (none included)."""
    if not pattern:
        return not parts
    if pattern[0] == "**":
        return any(gate_match(pattern[1:], parts[i:]) for i in range(len(parts) + 1))
    return bool(parts) and fnmatch.fnmatchcase(parts[0], pattern[0]) and gate_match(pattern[1:], parts[1:])


def is_gate(rel: str, folder: bool, globs) -> bool:
    """G2: a path is a gate path when a glob matches it; a folder item, when it is above or below the fixed head of a
    glob (the parts before the first part with a wildcard), so it may hold a matching path."""
    parts = [p for p in PurePosixPath(rel).parts if p != "."]
    for glob_text in globs:
        pattern = glob_text.split("/")
        if folder:
            head = []
            for part in pattern:
                if WILDCARD.search(part):
                    break
                head.append(part)
            n = min(len(parts), len(head))
            if parts[:n] == head[:n]:
                return True
        elif gate_match(pattern, parts):
            return True
    return False


def grade_paths(o: Order, frags, globs) -> dict:
    """G1 (memo v4): the path items of the write list fragments `frags` ([(tree, items)] as fragments_of reads them,
    widening lines included), read as the close reads them (item_text, item_places), each full path once, sorted by
    the first rule that holds. A tree head with a placeholder (`<...>`) leaves its items unresolved. A path in the
    records folder (the return file included) is not counted. A path with a placeholder, and an item whose reading
    raises (`~` of no user), is unresolved. Each other path is read against the deepest tree the order names that
    holds it (named_trees; no git is asked, so a tree not made yet, a `~` tree head or a tree inside another
    repository reads the same); a path no named tree holds is read from its text and is never a gate path. A folder
    item (one spelling ending in `/`, or a folder that is there) is a test or a document as path_class tells, else
    two code paths; a file under a test folder or named as a test (TEST_NAME) is a test; a document or rule document
    that is not code by its suffix is a document; anything else is code. A path a gate glob matches (is_gate) is also
    a gate path. "paths" holds {full path: is a folder} of the counted paths."""
    records = PurePosixPath(o.records_rel).as_posix().rstrip("/")
    found = {"code": 0, "test": 0, "doc": 0, "gate": 0, "unresolved": [], "paths": {}}
    trees = named_trees(o, frags)
    seen = {}  # full path -> [tree path or None, path relative to it or None, a spelling ends in `/`]
    for tree, items in frags:
        for item in items:
            text = item_text(item)
            if text is None:
                continue  # a branch or worktree item, or an item outside the grammar (O10 fails it)
            if tree != "." and PLACEHOLDER.search(tree):
                found["unresolved"].append(text)
                continue
            try:
                full = item_places(o, tree, text)[2]
            except RESOLVE_ERRORS:  # F5: no traceback, the item is named in the failure
                found["unresolved"].append(text)
                continue
            base = max((t for t in trees if t == full or t in full.parents), key=lambda t: len(t.parts), default=None)
            rel = full.relative_to(base).as_posix() if base is not None else None
            if full == o.records or o.records in full.parents or (
                    rel is not None and (rel == records or rel.startswith(records + "/"))):
                continue
            if PLACEHOLDER.search(text):
                found["unresolved"].append(text)
                continue
            if full in seen:
                seen[full][2] = seen[full][2] or text.endswith("/")
                continue
            seen[full] = [base, rel, text.endswith("/")]
    for full, (base, rel, slash) in seen.items():
        folder = slash or full.is_dir()
        found["paths"][full] = folder
        facts = path_class(rel if rel is not None else full.as_posix(), folder)
        if folder:
            kind, weight = ("test", 1) if facts["test"] else ("doc", 1) if facts["doc"] else ("code", 2)
        elif facts["test"] or TEST_NAME.fullmatch(facts["name"]):
            kind, weight = "test", 1
        elif facts["doc"] and not facts["code"]:
            kind, weight = "doc", 1
        else:
            kind, weight = "code", 1
        found[kind] += weight
        found["gate"] += rel is not None and is_gate(rel, folder, globs)  # a path no named tree holds: no gate
    return found


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def propose(found: dict) -> tuple:
    """G1: (proposed grade or None, reason in the fixed words of GRADE_REASON and NO_GRADE_REASON)."""
    if found["unresolved"]:
        return None, plural(len(found["unresolved"]), "unresolved path")
    if found["gate"]:
        return "④", plural(found["gate"], "gate path")
    if found["code"]:
        return ("③" if found["code"] >= 2 else "②"), plural(found["code"], "code path")
    if found["test"]:
        return "②", "tests only"
    return "①", "docs only" if found["doc"] else "no paths"


def check_grade(o: Order, out: list):
    """G2, G3: for an implementation order, the proposed grade of the write list and its widening lines with the
    project layer's gate globs (rules_layer.grade_gates) goes in o.proposal, and the order fails when a gate line is
    wrong, a path cannot be resolved, the lowered-grade line is empty or appears twice, or the header grade is below
    the proposal without that line. The line is read above the first `## ` heading (header_lines)."""
    if o.stage != KO_WORDS["implementation"]:
        return
    rl = load_sibling("rules_layer")
    globs, o.gate_notes, problems = rl.grade_gates(rl.user_file(o.home)[0], rl.project_file(o.top)[0],
                                                   rl.tracked_file(o.top))
    if problems:
        o.proposal = (None, "grade-gates not read")
        out += [f"order: {one_line(p)}; the grade cannot be proposed (write one gate: <glob> per line)"
                for p in problems]
        return
    try:
        found = grade_paths(o, fragments_of(o.value("write_list")) + widened(o), globs)
    except Exception as exc:  # a path the system cannot read (a link loop, no permission): no proposal, no pass
        o.proposal = (None, "path read error")
        out.append(f"order: the grade cannot be proposed: a write list path cannot be read ({type(exc).__name__})")
        return
    grade, reason = o.proposal = propose(found)
    name = label("lowered")
    lowered = [r for r in (line_after(ln, KO_LABELS["lowered"]) for ln in header_lines(o)) if r is not None]
    if len(lowered) > 1:
        out.append(f"order: line {name} appears {len(lowered)} times")
    elif lowered and not lowered[0]:
        out.append(f"order: line {name} is empty (write the reason the header grade is below the proposal)")
    if grade is None:
        shown = ", ".join(one_line(t) for t in found["unresolved"][:5])
        out.append(f"order: write list paths cannot be resolved ({shown}); fix each so the tree it belongs to and its "
                   f"path can be told (a {name} line does not pass this)")
    elif o.grade is not None and GRADES.index(o.grade) < GRADES.index(grade) and not (lowered and lowered[0]):
        out.append(f"order: header grade {o.grade} is below the proposed grade {grade} ({reason}); raise the header "
                   f"grade, or write one line {KO_LABELS['lowered']} <reason> above the first ## heading")


def branches_of(frags) -> set:
    """The branches the branch items of write list fragments name."""
    return {m.group(1) for _, items in frags for m in map(BRANCH_ANY.match, items) if m}


def live_rows(o: Order) -> list:
    """[(branch, count)] of the live rows, None for what check_rows refuses (or a count not filled in yet)."""
    out = []
    for m in map(ROW.match, o.rows):
        if m and m.group(2) == "live":
            branch, count = ONE_COMMAND.fullmatch(m.group(3).strip()), LIVE_EXPECT.fullmatch(m.group(4).strip())
            out.append((branch.group(1) if branch else None, int(count.group(1)) if count and count.group(1) else None))
    return out


def order_record(o: Order, full: Path) -> bool:
    """True for a record of this order in its area folder: a file named after it, a main note or a registry file."""
    return o.area is not None and full.parent == o.area and (
        full.name.startswith(f"{o.name}-") or full.name in PAIR or MAIN_OWNED.fullmatch(full.name) is not None)


def live_paths(o: Order, out: list) -> tuple:
    """(number, branches) of the live paths: the write list and widening items a glob of the project layer's
    `## live-gate` matches (rules_layer.live_gates), and the branches the write list names in the trees of those
    items. An item is read against the trees the order names that hold it, from the deepest up to the first one a glob
    matches in, so a worktree item for the live folder itself hides none of its paths; an item written in the fragment
    of its deepest tree is read against that tree alone (a subfolder given as the tree: X2 stops the close). That is
    one difference from how check_grade reads a gate path (the deepest tree alone); two more: an absolute item is
    matched as written and with its links followed (a link in a live folder is replaced where it stands), and only the
    order's own records in its area folder are left out (order_record), so a live folder that holds records_root stays
    live. A wrong line of the section and a path that cannot be read are
    failures in `out`; the notes of the section join o.gate_notes. What check_grade said already is not said twice."""
    rl = load_sibling("rules_layer")
    globs, notes, problems = rl.live_gates(rl.user_file(o.home)[0], rl.project_file(o.top)[0], rl.tracked_file(o.top))
    o.gate_notes = o.gate_notes + [n for n in notes if n not in o.gate_notes]
    out += [f"order: {one_line(p)}; the live paths cannot be told (write one live: <glob> per line)" for p in problems
            if not any(ln.startswith(f"order: {one_line(p)};") for ln in out)]
    if not globs:
        return 0, set()
    frags = fragments_of(o.value("write_list")) + widened(o)
    try:
        trees, hit, found = named_trees(o, frags), set(), set()
        for tree, items in frags:
            for text in filter(None, map(item_text, items)):
                if PLACEHOLDER.search(text) or tree != "." and PLACEHOLDER.search(tree):
                    continue  # no path yet: check_grade fails the order for it
                full = item_places(o, tree, text)[2]
                if order_record(o, full):
                    continue
                folder = text.endswith("/") or full.is_dir()
                for path in {full, Path(os.path.normpath(tree_path(o, tree) / Path(text).expanduser()))}:
                    holds = [up for up in (path, *path.parents) if up.resolve() in trees]
                    if holds and holds[0].resolve() == tree_path(o, tree):
                        del holds[1:]
                    root = next((up for up in holds if is_gate(path.relative_to(up).as_posix(), folder, globs)), None)
                    if root is not None:
                        hit.add(root.resolve())
                        found.add(full)
        return len(found), branches_of(f for f in frags if tree_path(o, f[0]) in hit)
    except Exception as exc:  # as in check_grade: what cannot be read is never read as no live path
        out.append(f"order: the live paths cannot be told: a write list path cannot be read ({type(exc).__name__})")
        return 0, set()


def check_live(o: Order, out: list):
    """O16: an implementation order with live paths (live_paths) holds the live row, for the one branch they are on."""
    if o.stage != KO_WORDS["implementation"]:
        return
    count, on = live_paths(o, out)
    if not count:
        return
    rows, shown_on = live_rows(o), ", ".join(one_line(b) for b in sorted(on))
    if len(on) > 1:
        out.append(f"order: live row: the live paths are on {len(on)} branches ({shown_on}) and an order takes one "
                   f"live row; split the order")
    elif not rows:
        out.append(f"order: live row missing: the write list holds {plural(count, 'live path')} (## live-gate); " + (
            f"add - C<n> · live: `{shown_on}` → green >= <number of all scenarios>" if on else
            "it names no branch for their tree: add the branch item, and a live row for it"))
    elif rows[0][0] is not None and {rows[0][0]} != on:
        out.append(f"order: live row names {one_line(rows[0][0])}, the live paths are on {shown_on or 'no branch'}")


def grade_line(o: Order) -> list:
    """G5: [the grade line] for an implementation order, else []."""
    if o.stage != KO_WORDS["implementation"] or o.proposal is None:
        return []
    grade, reason = o.proposal
    return [GRADE_LINE_TEXT.format(grade=grade or "unavailable", reason=reason, header=o.grade or "unavailable")]


def upgrade_values(o: Order) -> set:
    """The grades (as ①..④) the upgrade lines above the first `## ` heading name. Text in parentheses is left out;
    the values are split at `·`, `,` and `/`, and only the first token of a value counts: ① to ④, or one digit 1 to 4
    alone (not the 1 of a word like 1st)."""
    found = set()
    for line in header_lines(o):
        for head in (KO_LABELS["upgrade"], UPGRADE_ENGLISH):
            text = line_after(line, head)
            if text is None:
                continue
            while re.search(r"\([^()]*\)", text):
                text = re.sub(r"\([^()]*\)", "", text)
            for value in re.split(r"\s*[·,/]\s*", text):
                m = GRADE_TOKEN.match(value.strip())
                if m:
                    found.add(m.group(1) if m.group(1) in GRADES else GRADES[int(m.group(1)) - 1])
    return found


def grade_warnings(o: Order) -> list:
    """The `WARNING:` line W4 for an order at the implementation stage. The only place that judges it, so a decision
    to drop the warning changes this function alone."""
    if o.stage != KO_WORDS["implementation"] or o.grade is None:
        return []
    return [GRADE_WARNINGS[0]] if o.grade in "①②③" and "①" in upgrade_values(o) else []


def tree_branch_warnings(o: Order) -> list:
    """closepre D3: [BRANCH_WARNING_TEXT] for an implementation order whose tree line names a branch
    (`<branch word> `<name>``, the name of BRANCH_NAME) that no branch item of the write list names, else []. Text only:
    no git command runs, so an order without that line or name, or with another name, gets no line."""
    if o.stage != KO_WORDS["implementation"] or o.grade is None:
        return []
    found = re.search(re.escape(KO_WORDS["branch"]) + r" `([^`]+)`", o.value("tree") or "")
    if not found or not re.fullmatch(BRANCH_NAME, found.group(1)):
        return []
    item = re.compile("^" + re.escape(KO_WORDS["branch"]) + r" `([^`]+)`\(")
    listed = {m.group(1) for _, items in fragments(o) for m in map(item.match, items) if m}
    return [] if found.group(1) in listed else [BRANCH_WARNING_TEXT.format(name=found.group(1))]


def sealed_note(o: Order) -> list:
    """closepre D4: [SEALED_NOTE_TEXT] with the number of fixed files of the seal's baseline entry, after a seal step
    that passed for an implementation order, else [] (a seal that cannot be read gives no line)."""
    if o.stage != KO_WORDS["implementation"] or o.grade is None:
        return []
    data = read_seal(seal_dir(o) / f"{o.name}.json")
    try:
        files = baseline(data)[0]["files"]
        count = sum(1 for e in files.values() if isinstance(e, dict) and e.get("kind") == "fixed")
    except (TypeError, KeyError, IndexError, AttributeError):
        return []
    return [SEALED_NOTE_TEXT.format(count=count)]


def warnings_of(o: Order) -> list:
    """grade_warnings, which never changes an exit code: an error while judging them is one warning line."""
    try:
        return grade_warnings(o)
    except Exception as exc:  # a path the system cannot read (a link loop) must not turn a pass into a crash
        return [f"WARNING: grade warnings skipped ({type(exc).__name__})"]


def question_items(o: Order) -> list:
    """The order's question files: write list items (its line and the widening lines, widened) named
    `<name>-question.md` directly in the area folder, as absolute paths (each item read as item_places reads it). A
    question file of another name is not this order's."""
    if o.name is None or o.area is None:
        return []
    want, area, out = f"{o.name}-question.md", o.area.resolve(), []
    for tree, items in fragments_of(o.value("write_list")) + widened(o):
        for item in items:
            m = PATH_ITEM.match(item)
            if not m or PLACEHOLDER.search(m.group(1)):
                continue
            try:  # an item that cannot be resolved names no question file (the order check fails it, F5)
                full = item_places(o, tree, m.group(1))[2]
                here = full.parent.resolve()
            except RESOLVE_ERRORS:
                continue
            if full.name == want and here == area and full not in out:
                out.append(full)
    return out


def check_premise(o: Order, out: list):
    """Reads the rules file lines the order text cites (rules_layer.rule_cites with the premise section's rule-files,
    read_cite) into o.premise, which the seal keeps: {"cites": [{"cite", "kind", "line"}, a line not read with "line"
    None and its "reason"], "layer": {"rule-files": [...]}}. A reseal keeps the line its baseline entry holds for a
    cite, and the first CITES_PER_ORDER cites are read (the rest are lines not read). An order with a question file
    (question_items) whose seal is not written yet or whose first entry holds premise fails for each cite outside the
    closed list and each line that cannot be read, except a cite its baseline entry already lists (a reseal refuses
    only what the appended text cites); any other order is only read, so an order sealed before this check is not
    refused at a reseal."""
    rl = load_sibling("rules_layer")
    home = Path(o.home) if o.home is not None else Path.home()
    layer, _ = rl.premise(rl.user_file(o.home)[0], rl.project_file(o.top)[0])
    seal = read_seal(seal_dir(o) / f"{o.name}.json") if o.name else None
    if isinstance(seal, dict) and seal.get("area") != str(o.area):  # another area's order of the same name
        seal = None
    carried, known = {}, set()
    if isinstance(seal, dict):
        kept = baseline(seal)[0].get("premise")
        listed = kept.get("cites") if isinstance(kept, dict) else None
        for c in listed if isinstance(listed, list) else []:
            if isinstance(c, dict) and isinstance(c.get("cite"), str):
                known.add(c["cite"])
            if isinstance(c, dict) and isinstance(c.get("cite"), str) and isinstance(c.get("line"), str):
                carried[c["cite"]] = c["line"]
    question = bool(question_items(o)) and (not isinstance(seal, dict)
                                           or isinstance(seal["entries"][0].get("premise"), dict))
    cites = []
    for cite in rl.rule_cites(o.text, layer["rule-files"]):
        if cite["cite"] in carried:  # a reseal keeps the line the baseline entry read
            got, why = {"line": carried[cite["cite"]]}, None
        elif len(cites) >= CITES_PER_ORDER:
            got, why = {"line": None}, f"too many citations in the order (the first {CITES_PER_ORDER} are read)"
        else:
            got, why = rl.read_cite(o.top, home, cite)
            got = got or {"line": None}
        held = {"cite": cite["cite"], "kind": cite["kind"], "line": got["line"]}
        if held["line"] is None:
            held["reason"] = why
        cites.append(held)
        if cite["cite"] in known:  # a cite the baseline entry already listed is not refused again
            continue
        if question and got["line"] is None:
            if cite["kind"] == "outside":
                out.append(f"order: premise: {cite['cite']} is outside the closed list (a rules file of this "
                           f"repository, ~/.claude/rules/<name>.md or ~/.claude/CLAUDE.md)")
            else:
                out.append(f"order: premise: cannot read {cite['cite']} ({why}); a question file in the write list "
                           f"needs every cited rules line read at the seal")
    o.premise = {"cites": cites, "layer": {"rule-files": list(layer["rule-files"])}}


def check_placeholders(o: Order, out: list):
    """U2 (O15): a placeholder the plan template leaves (a `<<...>>` word equal to one of PLACEHOLDERS) on any line,
    at every stage: one failure naming the line numbers, none of the order's text. Other `<<` and `>>` text is not
    a placeholder, so an order that only writes about them is not refused. LIVE_HOLDER counts in a live row only."""
    lines = o.text.split("\n")
    held = {n for n, line in visible(lines) if LIVE_HOLDER in line and line.rstrip() in o.rows
            and (m := ROW.match(line.rstrip())) and m.group(2) == "live"}
    found = [str(n) for n, line in enumerate(lines, 1)
             if n - 1 in held or any(f"<<{word}>>" in PLACEHOLDERS for word in PLACEHOLDER_WORD.findall(line))]
    if found:
        many = len(found) > 1
        out.append(f"order: unfilled placeholder{'s' if many else ''} on line{'s' if many else ''} "
                   f"{', '.join(found)}; fill each before the order is checked")


def exempt_check(top: Path, key: str, rnd, home=None) -> str | None:
    """None when review_exempt.py check (with the question rule) passes for `key`, round `rnd`; else why."""
    argv = [sys.executable, str(SCRIPTS / "review_exempt.py"), "check", str(top), "--key", key, "--round", str(rnd),
            "--require-key-in-question"] + (["--home", str(home)] if home else [])
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60,
                              env={**os.environ, "DEVENV_USAGE_CALLER": "dispatch_check.py"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"the exempt check could not run ({type(exc).__name__})"
    if proc.returncode == 0:
        return None
    return next((ln.strip() for ln in reversed(proc.stderr.splitlines()) if ln.strip()), f"exit {proc.returncode}")


def check_order(path: Path, home, closing=False, amended=False, raw: bytes | None = None) -> list:
    """(failure lines, Order). `closing`: the checks the close runs again (X0); `amended`: the close takes appended
    text (`--order-amended`), so the proposed grade is worked out again (G3); `raw`: the order's bytes, read from
    memory (U2: `plan` checks a template it has not written). The failure lines of the area and the setup also go in
    `o.env`."""
    o = Order(path, home, raw)
    out = []

    def setup(check, *args):  # U2: the lines `check` adds are of the area or the setup, not of the order's text
        before = len(out)
        check(o, out, *args)
        o.env.extend(out[before:])

    check_required(o, out)
    check_placeholders(o, out)
    check_header(o, out)
    check_rows(o, out)
    setup(check_prior, closing)
    returns = check_write_list(o, out)
    if returns and not closing:  # D2 asks the order, not the close (X4 judges the return itself)
        check_return_heads(o, out)
    check_raised_by(o, out)
    if amended or not closing:  # G3: a close without --order-amended does not work the grade out again
        check_grade(o, out)
        check_live(o, out)
    setup(check_layer)
    if not closing:  # O12 judges the next order, not the closing of this one
        setup(check_registry)
    if not closing:  # a citation is read once, at order time; close judges from the seal and reads the lines again only to list a changed one (premise_changes)
        check_premise(o, out)
        if o.name is not None:  # the structure gate (review_rounds.gate_problem), judged even for a closed order
            rr = load_sibling("review_rounds")
            state = o.improve / rr.STATE_PART
            try:
                rows = rr.read_rows(state / rr.LEDGER_NAME, o.top)
            except rr.Stop as exc:
                out.append(f"order: the round ledger cannot be read for the structure gate ({exc.reason})")
                o.env.append(out[-1])
            else:
                why = rr.gate_problem(rows, state, o.top, o.name, o.path.parent,
                                      lambda k, r: exempt_check(o.top, k, r, o.home), False)
                if why:
                    out.append(f"order: {why}")
                    o.env.append(out[-1])
    return list(dict.fromkeys(out)), o


def short(commit) -> str:
    return commit[:12] if commit else "no commit"


def common_dir(folder: Path):
    """The git common folder (shared by a main worktree and its linked worktrees) of `folder`, or None. The path is
    read whole (G5): bytes, only git's line feed removed, None when it is not UTF-8."""
    out = git_path(folder, "rev-parse", "--git-common-dir")
    return (Path(folder) / out).resolve() if out else None


def git_path(where, *args):
    """The one path or name a git command prints on a line, read whole (G5): its bytes without git's final line
    feed, decoded as UTF-8. None when git fails, prints nothing, or the bytes are not UTF-8."""
    out = git_bytes(where, *args)
    if not out:
        return None
    try:
        return (out[:-1] if out.endswith(b"\n") else out).decode("utf-8")
    except UnicodeDecodeError:
        return None


def git_text(raw: bytes) -> str:
    """Bytes git printed, decoded as git_out decodes them (UTF-8 with replacement, text-mode line ends), so a line
    the close prints from a name reads as it read before (G5, G7)."""
    return raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def repository_problem(o: Order, cwd: Path) -> str | None:
    """Why the order is not one of the current folder's repository, or None."""
    here = common_dir(cwd)
    if here is None:
        return (f"the current folder is not in a git repository ({cwd}); the check runs from the toplevel of the "
                f"repository that dispatches the order")
    if common_dir(o.path.parent) != here:
        return (f"the order is in another repository ({o.top}) than the current folder ({cwd}); an order is checked "
                f"from its own repository")
    return None


def audit(folder: Path, home) -> tuple:
    rules = load_sibling("rules_layer")
    found = rules.describe_paths(folder, home, main_worktree=True)
    problem = rules.strict_problem(found, folder, key="records_root", main_worktree=True)
    if problem:
        raise Stop(f"audit: records_root does not resolve for {folder}: {problem}")
    top = Path(found["toplevel"]).resolve()
    records = (top / found["values"]["records_root"][0]).resolve()
    if folder.resolve().parent != records:
        return EXIT_USAGE, [f"audit: {folder} is not an area folder under records_root ({records})"]
    seal = top / found["values"]["improve_root"][0]
    seal = seal.joinpath(*SEAL_PARTS)
    lines = [f"audit: {n} closed without a registry row; write it first" for n in closed_without_row(seal, folder)]
    lines += [f"audit: {n} has a Completed registry row but no closed marker" for n in completed_unclosed(seal, folder)]
    failed = len(lines)
    if seal.is_dir():
        for p in sorted(seal.iterdir()):
            name = p.name[:-len(".json")]
            if p.name.endswith(".json") and (folder / f"{name}{ORDER_SUFFIX}").is_file():
                marker = seal / f"{name}.closed"
                if not marker.exists():
                    lines.append(f"audit: open order {name} (sealed, not closed)")
                elif marker_of(marker).get("undone"):
                    lines.append(f"audit: open order {name} (closed before, its last closing check did not pass)")
    lines.append(f"audit: FAIL {failed}" if failed else "audit: PASS")
    return (EXIT_FAIL if failed else 0), lines


# --- seal (O13) -----------------------------------------------------------------------------------------
def git_out(where, *args):
    """stdout of a git command in `where`, None when it fails or cannot run."""
    try:
        proc = subprocess.run(["git", "-C", str(where), *args], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60, env=git_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def seal_dir(o: Order) -> Path:
    return o.improve.joinpath(*SEAL_PARTS)


def ignored(rel: PurePosixPath) -> bool:
    """Tool state, not records: `__pycache__` and every path part that starts with a dot."""
    return any(part == "__pycache__" or part.startswith(".") for part in rel.parts)


def area_files(area: Path) -> dict:
    """{absolute path: kind} of the files of the area folder: the registry pair append, every other file fixed."""
    out = {}
    for path in load_sibling("evidence_seal").walk(area):
        rel = PurePosixPath(path.relative_to(area).as_posix())
        if not ignored(rel):
            out[str(path)] = "append" if rel.as_posix() in PAIR else "fixed"
    return out


def area_links(area: Path) -> set:
    """The symbolic links of the area folder (evidence_seal.walk leaves them out), tool state left out."""
    out = set()
    for here, dirs, names in os.walk(area):
        for name in names + dirs:
            path = Path(here) / name
            rel = PurePosixPath(path.relative_to(area).as_posix())
            if path.is_symlink() and not ignored(rel):
                out.add(str(path))
    return out


def read_text_or_none(path) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def fragments(o: Order) -> list:
    """[(tree, [item, ...])] of the write list: the tree as the tree head spells it, `.` for the engine repository."""
    return fragments_of(o.value("write_list"))


def write_list_line(text: str) -> str | None:
    """The value of the one write list line of an order text (outside code fences), None without exactly one."""
    head = KO_LABELS["write_list"]
    found = [ln[len(head):].strip() for _, ln in visible(text.splitlines()) if ln.startswith(head)]
    return found[0] if len(found) == 1 else None


def fragments_of(line) -> list:
    """fragments() of a write list value: `;`-separated fragments, each with an optional tree head."""
    out = []
    for fragment in split_outside(line or "", ";"):
        fragment = fragment.strip()
        head = TREE_HEAD.match(fragment)
        tree = head.group(1) if head and head.group(1) else "."
        if head:
            fragment = fragment[head.end():]
        out.append((tree, [x.strip() for x in split_outside(fragment, " · ") if x.strip()]))
    return out


def tree_path(o: Order, tree: str) -> Path:
    return o.top if tree == "." else under_top(o, tree).resolve()


def branches(top: Path):
    """{local branch: commit}, None when git fails (a failure is never an empty dict). Read as bytes and split at
    git's own line feeds only (G5): a ref name may hold U+2028 and the like (which splitlines() would split at),
    never a line feed, a carriage return or a tab, so the text read splits whole. The name is the full ref without
    `refs/heads/`: git's own short name of a branch with a tag of its name is `heads/<name>`."""
    text = git_out(top, "for-each-ref", "--format=%(refname)%09%(objectname)", "refs/heads")
    return None if text is None else dict(line[len("refs/heads/"):].split("\t", 1) for line in text.split("\n")
                                          if "\t" in line)


def branch_of(where):
    """The short name of the branch the tree `where` is on (`git symbolic-ref -q HEAD`), None when HEAD is detached
    or git cannot tell (never a guess from a commit id). The name is read whole (F6, G5: git_path)."""
    ref = git_path(where, "symbolic-ref", "-q", "HEAD") or ""
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") and len(ref) > len("refs/heads/") else None


def worktrees(top: Path, lossy=None):
    """The sorted real paths of `git worktree list`, None when git fails (a failure is never an empty list). Split
    at git's NUL (`--porcelain -z`, G5), never at a line separator inside a path. A path git_out could not give whole
    (bytes that are not UTF-8 read as U+FFFD, a carriage return read as a line feed) is read as before and, when
    `lossy` is a set, added to it (the close confirms nothing on it)."""
    text = git_out(top, "worktree", "list", "--porcelain", "-z")
    if text is None:
        return None
    out = []
    for item in text.split("\0"):
        if item.startswith("worktree "):
            name = item[len("worktree "):]
            path = str(Path(name).resolve())
            out.append(path)
            if lossy is not None and (REPLACEMENT in name or "\n" in name):
                lossy.add(path)
    return sorted(out)


def file_state(path: Path):
    """What a status path holds now: the sha256 of a file, `link:<target>` for a link, `dir` for a folder, None
    when it is missing or cannot be read."""
    try:
        if path.is_symlink():
            return "link:" + os.readlink(path)
        if path.is_dir():
            return "dir"
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    except OSError:
        return None


def status_paths(where: Path, submodules=False):
    """The paths `git status` names in the tree (renames: both paths), None when git fails there. Read as bytes
    and decoded as before (git_text). `submodules`: no submodule setting hides a change (`--ignore-submodules=none`,
    G1)."""
    raw = git_bytes(where, "status", "--porcelain=v1", "-z", "--untracked-files=all",
                    *(["--ignore-submodules=none"] if submodules else []))
    if raw is None:
        return None
    out = git_text(raw)
    found, records, i = set(), out.split("\0"), 0
    while i < len(records):
        rec = records[i]
        if len(rec) > 3:
            found.add(rec[3:])
            if rec[0] in "RC" and i + 1 < len(records) and records[i + 1]:  # the next record: the original path
                i += 1
                found.add(records[i])
        i += 1
    return found


def tree_status(where: Path):
    """{path: file_state} of the paths `git status` names in the tree, None when git fails there."""
    found = status_paths(where)
    return None if found is None else {rel: file_state(where / rel) for rel in sorted(found)}


def tree_id(where: Path):
    """[path of the git folder of the worktree `where`, its inode]: a moved tree and one put on another branch keep
    both; a tree made again may get the name of a removed one's folder, so the inode counts too. None when git cannot
    tell."""
    out = git_path(where, "rev-parse", "--git-dir")
    try:
        folder = (where / out).resolve() if out else None
        return [str(folder), folder.stat().st_ino] if folder else None
    except OSError:
        return None


def snapshot(o: Order, reason) -> dict:
    files = area_files(o.area)
    texts = {p: read_text_or_none(p) for p in files if Path(p).name in PAIR or Path(p) == o.path.resolve()}
    trees = {}
    for tree, _ in fragments(o):
        where = tree_path(o, tree)
        head = git_out(where, "rev-parse", "--verify", "-q", "HEAD") if where.is_dir() else None
        trees[tree] = {"path": str(where), "head": head.strip() if head else None,
                       "status": tree_status(where) if head else None,
                       "on": branch_of(where) if head else None}  # S1: the branch the tree is on, None detached
        if not head:  # a tree made after the seal: close starts from the sealed commits (fork_point)
            base = git_out(o.top, "rev-parse", "--verify", "-q", "HEAD")
            trees[tree]["base"] = base.strip() if base else None
    listed = {t["path"] for t in trees.values()}
    found, heads = worktrees(o.top), branches(o.top)
    if found is None or heads is None:
        raise Stop(f"order: cannot seal {o.name}: git {'worktree list' if found is None else 'for-each-ref'} failed "
                   f"in {o.top}")
    others = {p: tree_status(Path(p)) for p in found if p not in listed}
    now = time.time_ns()
    entry = {"made": datetime.fromtimestamp(now / 1e9, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "made_ns": now, "reason": reason, "files": load_sibling("evidence_seal").fingerprint(files),
             "links": sorted(area_links(o.area)), "texts": texts, "trees": trees, "branches": heads,
             "worktrees": found, "others": others,
             "ids": {p: tree_id(Path(p)) or tree_id(Path(p)) for p in (*sorted(listed), *others)},  # read once more
             "premise": o.premise}  # the cited rules lines (check_premise); close judges from them and reads the files again only to list a changed line (premise_changes)
    if reason is not None:
        entry["used"] = False
    return entry


def read_seal(path: Path):
    """The seal's data, None when there is none, or "broken" when it cannot be read as a seal."""
    if not path.exists() and not path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return "broken"
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
        return "broken"
    return data


def write_json(path: Path, data, exclusive=False) -> None:
    """Writes `data` through a temporary file in the same folder: os.replace, or a link that never replaces a file
    that is there (`exclusive`; FileExistsError then). Raises OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        if exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


CHANGED_WHILE_CHECKED = ("order: the order file changed while it was checked (the bytes the seal would record are not "
                         "the bytes checked); nothing is sealed. Run the check again")


def checked_entry(o: Order, reason) -> dict | None:
    """snapshot(o, reason) when the order bytes it records (the fingerprint's sha256 and the text) are the bytes the
    checks read and the file still holds them after the snapshot; else None (G3)."""
    entry = snapshot(o, reason)
    mine = o.path.resolve()
    files = entry.get("files") or {}
    sha = next((e.get("sha") for k, e in files.items() if Path(k) == mine and isinstance(e, dict)), None)
    text = next((t for k, t in (entry.get("texts") or {}).items() if Path(k) == mine), None)
    try:
        now = o.path.read_bytes()
    except OSError:
        return None
    if sha != hashlib.sha256(o.raw).hexdigest() or text != o.text or now != o.raw:
        return None
    return entry


def seal_order(o: Order, reseal) -> tuple:
    """(exit code, lines) of the seal step after the checks passed (O13). A seal records the order bytes the checks
    read, or nothing (checked_entry)."""
    path = seal_dir(o) / f"{o.name}.json"
    if git_quiet(o.top, "check-ignore", "-q", "--", str(path)) != 0:  # the seal holds paths, texts and worktrees
        return EXIT_CONFIG, [f"order: improve_root must be git-ignored ({shown(o, o.improve)}); the seal of {o.name} "
                             f"is not written. Ignore it in .gitignore, or tell the user"]
    data = read_seal(path)
    try:
        if isinstance(data, dict) and data.get("area") != str(o.area):
            return EXIT_FAIL, [f"order: seal of {o.name} belongs to {data.get('area')}"]
        if reseal is not None:
            if data is None:
                return EXIT_FAIL, [f"order: no seal for {o.name} to reseal; dispatch it without --reseal"]
            if data == "broken":
                return EXIT_FAIL, [f"order: seal {path} cannot be read; report it to the user"]
            entry = checked_entry(o, reseal)
            if entry is None:
                return EXIT_FAIL, [CHANGED_WHILE_CHECKED]
            data["entries"].append(entry)
            write_json(path, data)
            return 0, [f"order: PASS {o.name} (reseal entry {len(data['entries'])} added: {one_line(reseal)})"]
        if data is not None:
            last = data["entries"][-1] if data != "broken" else {}
            if last.get("reason") is not None and last.get("used") is False:
                last["used"] = True
                write_json(path, data)
                return 0, [f"order: PASS {o.name} (resealed: {one_line(last['reason'])})"]
            made = data["entries"][0].get("made", "?") if data != "broken" else "?, unreadable"
            return EXIT_FAIL, [f"order: seal exists for {o.name} (sealed {made}); main may add --reseal <reason>"]
        entry = checked_entry(o, None)
        if entry is None:
            return EXIT_FAIL, [CHANGED_WHILE_CHECKED]
        try:
            write_json(path, {"version": SEAL_VERSION, "order": o.name, "area": str(o.area),
                              "entries": [entry]}, exclusive=True)
        except FileExistsError:
            return EXIT_FAIL, [f"order: seal exists for {o.name} (written alongside this call)"]
    except OSError as exc:
        raise Stop(f"order: cannot write seal {path} ({type(exc).__name__})")
    return 0, [f"order: PASS {o.name}"]


# --- close (X0 to X9) ----------------------------------------------------------------------------------
def shown(o: Order, path) -> str:
    path = Path(path)
    try:
        return path.relative_to(o.top).as_posix()
    except ValueError:
        return str(path)


def kept_lines(old: str, new: str) -> bool:
    """True when every line of `old` is in `new`, in order (rows only added)."""
    lines = iter(new.split("\n"))  # only a line feed ends a line (U+2028 and the like do not)
    return all(any(line == other for other in lines) for line in old.split("\n"))


def amended_only(old, new) -> bool:
    """True when `new` is `old` with text appended after the after-dispatch section heading."""
    if old is None or new is None or not new.startswith(old):
        return False
    heads = [ln.strip() for _, ln in visible(old.splitlines()) if ln.startswith("## ")]
    if heads and heads[-1] == KO_LABELS["after"]:
        return True
    added = [ln.strip() for ln in new[len(old):].splitlines() if ln.strip()]
    return bool(added) and added[0] == KO_LABELS["after"]


def widened(o: Order) -> list:
    """[(tree, [item, ...])] of the write list widening lines of the after-dispatch section, read as the write list
    is (fragments_of): a widening without a tree head widens the engine repository only."""
    out, section = [], False
    for _, line in visible(o.lines):
        if line.startswith("## "):
            section = line.strip() == KO_LABELS["after"]
            continue
        text = line[2:] if line.startswith("- ") else line
        if section and text.startswith(KO_LABELS["widen"]):
            out += fragments_of(text[len(KO_LABELS["widen"]):].strip())
    return out


def marker_of(path: Path) -> dict:
    """The closed marker's data ({} when it holds no JSON object)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def first_close(path: Path) -> tuple:
    """U4: (the marker's data, the time in ns its order first closed) read once: `first_closed`, or the marker file's
    time for a marker read whole that has no such key (one written before it). (None, None) when the marker cannot be
    read whole (an I/O error, not a JSON object, a `first_closed` that is no integer): never the file's time then."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "first_closed" not in data:
            return data, path.stat().st_mtime_ns
    except (OSError, UnicodeDecodeError, ValueError):
        return None, None
    first = data.get("first_closed") if isinstance(data, dict) else None
    return (data, first) if type(first) is int else (None, None)


def last_close_fail(folder: Path, name: str):
    """The time (ns) of the last failed close in `<name>.close-fail` (one line `<ns> <time> failed <n>` per failure),
    None without a failure, and -1 for a file that cannot be read as such (it counts as a failure after any
    baseline)."""
    path = folder / f"{name}{CLOSE_FAIL}"
    if not path.exists() and not path.is_symlink():
        return None
    try:
        times = [int(ln.split()[0]) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except (OSError, UnicodeDecodeError, ValueError, IndexError):
        return -1
    return max(times) if times else None


def masks(folder: Path, name: str, made: int, notes=None) -> bool:
    """True when the sealed order `name` was open alongside a seal entry made at `made` and may still turn another
    order's failures into notes. A closed order (a closed marker that is not abandoned) masks when it closed after
    that entry; an abandoned one never. An order not closed masks unless a close of it failed after its own baseline
    (its last reseal entry, else its first entry): a reseal starts a fix pass, and the failures before it lapse. The
    time a closed order closed is first_close (T2: a close made again keeps the first one); a marker that cannot be
    read whole masks nothing, and adds one line to `notes` (U4)."""
    marker = folder / f"{name}.closed"
    if marker.exists():
        data, closed = first_close(marker)
        if data is None:
            if notes is not None:
                notes.append(f"close: main to sort: the closed marker of {name} cannot be read; it masks no other "
                             f"order's lines")
            return False
        return not data.get("abandoned") and closed > made
    failed = last_close_fail(folder, name)
    if failed is None:
        return True
    if failed == -1:
        return False
    data = read_seal(folder / f"{name}.json")
    base = baseline(data)[0].get("made_ns", 0) if isinstance(data, dict) else 0
    return not (isinstance(base, int) and failed > base)


def baseline(seal: dict) -> tuple:
    """(entry, failure lines) of a seal: the last entry `--reseal` wrote (a reason that is not blank), else the first
    entry. A later entry without such a reason was not written by `--reseal`: it fails and is never the baseline."""
    entries = seal["entries"]
    base, fails = entries[0], []
    for n, entry in enumerate(entries[1:], 2):
        reason = entry.get("reason")
        if isinstance(reason, str) and reason.strip():
            base = entry
        else:
            fails.append(f"close: seal entry without reason: entry {n} (not written by --reseal); report it to the "
                         f"user")
    return base, fails


def owner_of(rel: str, names) -> str | None:
    """The longest order name the area path is named after (`<name>-…` or `<name>.…`)."""
    found = [n for n in names if rel.startswith(n + "-") or rel.startswith(n + ".")]
    return max(found, key=len) if found else None


def area_changes(o: Order, entry: dict, amended: bool) -> tuple:
    """X1 after the seal is found: (failure lines, main sort lines, whether the order changed)."""
    es = load_sibling("evidence_seal")
    sealed = entry.get("files") if isinstance(entry.get("files"), dict) else {}
    texts = entry.get("texts") if isinstance(entry.get("texts"), dict) else {}
    current = area_files(o.area)
    files = dict(current)
    for p, e in sealed.items():
        files.setdefault(p, e.get("kind", "fixed") if isinstance(e, dict) else "fixed")
    after = es.fingerprint(files, sealed)
    changes = dict(es.compare(sealed, after))
    links = set(entry.get("links") or [])
    now_links = area_links(o.area)
    for p in links - now_links:
        changes[p] = "removed"
    sealed = dict(sealed, **{p: {"kind": "link"} for p in links})
    paths = sorted(set(changes) | {p for p in after if p not in sealed} | (now_links - links))
    fails, sort, order_changed = [], [], False
    for p in sorted(sealed):  # the registry pair: every sealed line kept, in order
        if Path(p).name in PAIR and Path(p).parent == o.area and sealed[p].get("kind") != "link":
            now = read_text_or_none(p) if os.path.isfile(p) else None
            if now is None:
                fails.append(f"close: {shown(o, p)} changed after dispatch ({KO_WORDS['gone']})")
            elif texts.get(p) is None or not kept_lines(texts[p], now):
                fails.append(f"close: {shown(o, p)} changed after dispatch ({KO_WORDS['append_violation']})")
            elif len(now.split("\n")) > len(texts[p].split("\n")):
                sort.append(f"close: main to sort: {shown(o, p)} "
                            f"(+{len(now.split(chr(10))) - len(texts[p].split(chr(10)))} lines)")
    for p in sorted(current):  # a registry pair file made after the seal: its rows were not there at dispatch
        if Path(p).name in PAIR and Path(p).parent == o.area and p not in sealed:
            fails.append(f"close: {shown(o, p)} changed after dispatch ({KO_WORDS['new']})")
    seals = seal_dir(o)
    names = {p.name[:-len(ORDER_SUFFIX)] for p in o.area.glob("*" + ORDER_SUFFIX)}
    names |= {Path(p).name[:-len(ORDER_SUFFIX)] for p in sealed if p.endswith(ORDER_SUFFIX)}
    made = entry.get("made_ns", 0)
    open_orders = sorted(n for n in names if n != o.name and (o.area / f"{n}{ORDER_SUFFIX}").is_file()
                         and (seals / f"{n}.json").is_file() and masks(seals, n, made))
    items = []  # (path, is a folder item); an item that cannot be resolved is left out here and fails in X2 (F5)
    for tree, its in fragments(o) + (widened(o) if amended else []):
        for m in (PATH_ITEM.match(i) for i in its):
            try:
                if m and (tree == "." or Path(m.group(1)).expanduser().is_absolute()):
                    items.append((under_top(o, m.group(1)).resolve(), m.group(1).endswith("/")))
            except RESOLVE_ERRORS:
                continue
    family = re.compile(re.escape(o.name) + r"-(?:judge-|structure-)?verdict(?:\.r[1-9][0-9]*)?\.md")
    for p in paths:
        try:
            rel = PurePosixPath(Path(p).relative_to(o.area).as_posix())
        except ValueError:
            continue
        if ignored(rel) or (rel.as_posix() in PAIR):
            continue
        kind = (KO_WORDS["new"] if p not in sealed else
                KO_WORDS["gone"] if changes.get(p) == "removed" else KO_WORDS["fixed"])
        if Path(p) == o.path.resolve():
            if amended and amended_only(texts.get(p), read_text_or_none(p)):
                continue
            order_changed = True
            fails.append(f"close: {shown(o, p)} changed after dispatch ({kind})")
            continue
        if MAIN_OWNED.fullmatch(rel.name):
            sort.append(f"close: main to sort: {shown(o, p)} (main-owned)")
            continue
        owner = owner_of(rel.as_posix(), names)
        if owner == o.name:
            listed = any(Path(p).is_relative_to(i) if folder else Path(p) == i for i, folder in items)
            if family.fullmatch(rel.as_posix()):
                if kind != KO_WORDS["new"]:  # a verdict there at the seal is kept as it was
                    fails.append(f"close: {shown(o, p)} changed after dispatch ({kind})")
            elif not listed:
                fails.append(f"close: {shown(o, p)} changed after dispatch ({kind})")
        elif owner is not None and ((seals / f"{owner}.json").is_file()
                                    or str(o.area / f"{owner}{ORDER_SUFFIX}") in sealed):
            sort.append(f"close: main to sort: {shown(o, p)} ({owner})")
        elif open_orders:
            sort.append(f"close: main to sort: {shown(o, p)} (no source; open: {', '.join(open_orders)})")
        else:
            fails.append(f"close: {shown(o, p)} has no source in this area")
    return fails, sort, order_changed


def allowed_in(rel: str, items) -> bool:
    return any(rel == i or (i.endswith("/") and rel.startswith(i)) for i in items)


def list_items(o: Order, frags, bad=None) -> tuple:
    """({tree path: [path relative to the tree, ...]}, {branch: actions}, {worktree path}) of write list fragments,
    each path item read by item_places (an absolute path outside its fragment's tree is not taken). With `bad` (a
    list), a tree head or an item that cannot be resolved is added to it and left out; without it, it raises."""
    listed, branch_items, worktree_items = {}, {}, set()
    for tree, its in frags:
        try:
            where = tree_path(o, tree)
        except RESOLVE_ERRORS:
            if bad is None:
                raise
            bad.append(tree)
            continue
        paths = listed.setdefault(str(where), [])
        for item in its:
            b, w, text = BRANCH_ANY.match(item), WORKTREE_ANY.match(item), item_text(item)
            try:
                if b:
                    branch_items[b.group(1)] = b.group(2)
                elif w:
                    worktree_items.add(str(under_top(o, w.group(1)).resolve()))
                elif text is not None:
                    rel = item_places(o, tree, text)[1]
                    if rel is not None:
                        paths.append(rel)
            except RESOLVE_ERRORS:
                if bad is None:
                    raise
                bad.append(item)
    return listed, branch_items, worktree_items


def closed_list(value):
    """The fragments a closed marker's `list` holds ([[tree, [item, ...]], ...]), None when it is not that shape."""
    if not isinstance(value, list) or not all(
            isinstance(f, list) and len(f) == 2 and isinstance(f[0], str) and isinstance(f[1], list)
            and all(isinstance(i, str) for i in f[1]) for f in value):
        return None
    return [(f[0], list(f[1])) for f in value]


def open_alongside(o: Order, entry: dict, notes=None) -> list:
    """[(name, fragments)] of the other orders open while this one is (masks: a seal in the seal folder, no failed
    close, not abandoned, no closed marker older than this seal entry), with the write list of the order text that
    seal's baseline entry holds (not the file now). An order closed with a marker that holds `list` (the write list
    its close checked, K3) masks with that list, so a reseal after its close widens nothing; a `list` that is not
    of that shape masks nothing, and a marker without `list` (an older close) is read as before. A closed marker that
    cannot be read whole masks nothing and adds a line to `notes` (U4)."""
    folder, made, out = seal_dir(o), entry.get("made_ns", 0), []
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        name = p.name[:-len(".json")]
        if name == o.name or not masks(folder, name, made, notes):
            continue
        marker = folder / f"{name}.closed"
        closed = marker_of(marker) if marker.exists() else {}
        if "list" in closed:
            frags = closed_list(closed["list"])
            if frags is not None:
                out.append((name, frags))
            continue
        data = read_seal(p)
        last = baseline(data)[0] if isinstance(data, dict) else {}
        texts = last.get("texts") if isinstance(last.get("texts"), dict) else {}
        text = next((t for k, t in texts.items() if Path(k).name == f"{name}{ORDER_SUFFIX}" and isinstance(t, str)),
                    None)
        line = write_list_line(text) if text is not None else None
        if line is not None:
            out.append((name, fragments_of(line)))
    return out


def fork_point(where: Path, sealed_tree: dict, entry: dict, at="HEAD") -> tuple:
    """(commit, None) to compare a tree that had no HEAD at the seal from: the first parent of the oldest commit of
    its first-parent line from `at` (the HEAD X2 read, K0) that no sealed branch (nor the sealed base HEAD) reaches;
    `at` itself when there is none. (None, why) when that commit cannot be found."""
    values = [v for v in (entry.get("branches") or {}).values() if isinstance(v, str)]
    if isinstance(sealed_tree.get("base"), str):
        values.append(sealed_tree["base"])
    if not values:
        return None, "the seal holds no commit"
    new = git_out(where, "rev-list", "--first-parent", at, "--not", *values)
    if new is None:
        return None, "git rev-list failed"
    new = new.split()
    found = git_out(where, "rev-parse", "--verify", "-q", f"{new[-1]}^1" if new else at)
    if not found:
        return None, f"no sealed commit to compare from: {new[-1][:12]} has no parent" if new else "no HEAD"
    return found.strip(), None


def git_bytes(where, *args):
    """stdout bytes of a git command in `where`, None when it fails or cannot run."""
    try:
        proc = subprocess.run(["git", "-C", str(where), *args], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=60, env=git_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def branch_tip(where, name: str):
    """The commit of the local branch `name` read by its exact ref (`git show-ref --verify --hash refs/heads/<name>`,
    Q5): a tag or another ref a looser lookup would take for it is no branch. None when there is no such branch."""
    out = git_out(where, "show-ref", "--verify", "--hash", f"refs/heads/{name}")
    out = out.strip() if out else ""
    return out if FULL_ID.fullmatch(out) else None


def head_state(where: Path, rel: str, at="HEAD"):
    """file_state of `rel` as HEAD (`at`, the HEAD X2 read) holds it: the sha256 of its blob, `link:<target>` for a
    link, `dir` for a tree or a submodule, None when HEAD lacks it, False when git cannot tell."""
    out = git_bytes(where, "ls-tree", "-z", at, "--", rel)
    if out is None:
        return False
    if not out:
        return None
    meta = out.split(b"\t", 1)[0].split()
    if len(meta) != 3:
        return False
    if meta[1] != b"blob":
        return "dir"
    data = git_bytes(where, "cat-file", "blob", meta[2].decode("ascii", "replace"))
    if data is None:
        return False
    return "link:" + os.fsdecode(data) if meta[0] == b"120000" else hashlib.sha256(data).hexdigest()


def merge_changes(where: Path, start: str, values, at="HEAD"):
    """The paths the merge commits after `start` up to `at` (none a sealed commit reaches) hold apart from what
    merging their two parents gives (`git merge-tree --write-tree`, git 2.38 or later): a conflict resolution or a
    change put into the merge itself. None when git cannot tell (a merge of more than two parents included)."""
    merges = git_out(where, "rev-list", "--merges", at, "--not", start, *values)
    if merges is None:
        return None
    out = set()
    for commit in merges.split():
        line = git_out(where, "rev-list", "--parents", "-n", "1", commit)
        parents = line.split()[1:] if line else []
        if len(parents) != 2:
            return None
        try:
            proc = subprocess.run(["git", "-C", str(where), "merge-tree", "--write-tree", *parents],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=60, env=git_env())
        except (OSError, subprocess.TimeoutExpired):
            return None
        tree = proc.stdout.split("\n", 1)[0].strip() if proc.returncode in (0, 1) else ""
        if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
            return None
        diff = git_out(where, "diff", "--name-only", "-z", "--no-renames", tree, commit)
        if diff is None:
            return None
        out.update(x for x in diff.split("\0") if x)
    return out


def changed_since(where: Path, start: str, sealed_status, values, at="HEAD") -> tuple:
    """(paths, pre-seal paths, None) a tree changed after the seal, or (None, None, why) when git cannot tell.
    Committed: the paths of the commits after `start` up to `at` (the HEAD X2 read once, K0) that no sealed commit
    reaches (`git log --no-merges <at> --not <start> <sealed branch values>`), so a merge of work that was there at
    the seal brings no path, and what the merges after `start` hold apart from merging their parents
    (merge_changes). A path dirty at the seal whose content at HEAD and in the tree is still the sealed one is not
    counted again (committed as it was) and is returned as a pre-seal path. Not committed: a `git status` path whose
    content (file_state) is not what it was at the seal, and a path dirty at the seal that changed since.
    The paths are the ones this check gave before (the same decoding and filter, G7). `lossy` (the fourth value) is
    True when any name of the log, judged on its bytes before any filter, starts or ends with a line feed (a name of
    line feeds alone included), holds a carriage return or is not UTF-8 (F6, G7); the close then
    confirms no path line of the tree on its own."""
    if git_out(where, "merge-base", "--is-ancestor", start, at) is None:
        return None, None, (f"HEAD no longer holds the sealed commit {start[:12]}: a rebase, amend or reset rewrote "
                            f"the branch after the seal, or another branch is checked out in that tree; to take in "
                            f"the integration branch, merge it, never rebase; once the branch is rewritten, seal "
                            f"again with `dispatch order <order> --reseal <reason>`, add the next commit on top (or "
                            f"confirm the branch with `--sorted <branch> --reason <text>`) and have the lane write its "
                            f"return again; a path outside the write list since the first seal still fails then. Or "
                            f"run its closure rows by hand, merge it by hand once they pass and give the order up "
                            f"with `dispatch close <order> --abandon --reason <text>`; a fix pass adds commits, it "
                            f"never rewrites them"), True
    log = git_bytes(where, "log", "--no-merges", "--format=", "--name-only", "-z", "--no-renames", at, "--not",
                    start, *values)
    now = status_paths(where)
    if log is None or now is None:
        return None, None, "git log or git status failed", True
    merged = merge_changes(where, start, values, at)
    if merged is None:
        return None, None, "git merge-tree failed for a merge since the seal", True
    sealed_status = sealed_status if isinstance(sealed_status, dict) else {}
    paths, pre = set(merged), set()
    # G7: the names exactly as before (git_text, then the old filter), and the loss checked apart, on every name
    lossy = any(x != x.strip(b"\n") or b"\r" in x or x.decode("utf-8", "replace").encode("utf-8") != x
                for x in log.split(b"\0") if x)
    names = [x for x in git_text(log).split("\0") if x.strip("\n")]
    for rel in {x.strip("\n") for x in names} - merged:
        if rel in sealed_status and file_state(where / rel) == sealed_status[rel] \
                and head_state(where, rel, at) == sealed_status[rel]:
            pre.add(rel)  # dirty at the seal and committed as it was
            continue
        paths.add(rel)
    for rel in now | set(sealed_status):
        if rel not in sealed_status or file_state(where / rel) != sealed_status[rel]:
            paths.add(rel)
    return paths, pre - paths, None, lossy


def tree_diff(where: Path, a: str, b: str):
    """{path: (mode at a, mode at b)} of the paths two commits hold otherwise, None when git cannot tell."""
    out = git_bytes(where, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--ignore-submodules=none", a, b)
    parts = git_text(out).split("\0") if out is not None else []
    return None if out is None else {name: tuple(meta[1:].split()[:2]) for meta, name in zip(parts[::2], parts[1::2])}


def trees_of(entry: dict) -> list:
    """The records of the trees a seal entry holds (`path`, `head`, `status`, `on`)."""
    trees = entry.get("trees")
    return [t for t in trees.values() if isinstance(t, dict)] if isinstance(trees, dict) else []


def stood_on(entries, entry: dict, where: Path, top: Path) -> set:
    """The branches the lane's tree `where` stood on at the seals up to the baseline `entry`: its own (by its path and
    by same_tree), and those of a tree an earlier entry names and the baseline does not (the lane went on in another
    tree), but not of the main worktree `top`."""
    out, kept, me = set(), [t.get("path") for t in trees_of(entry)] + [str(top)], tree_id(where)
    for old in entries:
        same = same_tree(old, where, me)
        out |= {t["on"] for t in trees_of(old) if isinstance(t.get("on"), str)
                and (t is same or t.get("path") == str(where) or t.get("path") not in kept)}
        if old is entry:
            break
    return out


def moved_from(trees, entry: dict) -> dict:
    """The one of `trees`, records of a first seal without an identity, that a lane's tree of another path and another
    branch was moved from: the baseline `entry` names it no more and no worktree was left at its path. {} when there is
    none, or more than one: never a guess."""
    kept = [t.get("path") for t in trees_of(entry)] + list(entry.get("worktrees") or [])
    gone = [t for t in trees if t.get("path") not in kept]
    return gone[0] if len(gone) == 1 else {}


def same_tree(old: dict, where: Path, me):
    """What the seal entry `old` holds of the tree whose tree_id is `me` (now at `where`), wherever it stood then: its
    record, {"status"} for a worktree the write list did not name, {} for none. None: a seal without identities, or
    `me` is None (git could not give it at the close)."""
    ids, others = old.get("ids"), old.get("others")
    if not isinstance(ids, dict) or me is None:
        return None
    held = {p: {"status": s} for p, s in others.items()} if isinstance(others, dict) else {}
    held.update((t.get("path"), t) for t in trees_of(old))
    found = [p for p in held if ids.get(p) == me]
    return held[str(where) if str(where) in found else found[0]] if found else {}


def unread_tree(old: dict, where: Path, on, entry: dict) -> dict:
    """For a tree same_tree finds nothing of: its record among those of `old` whose identity is null (git could not
    give it at the seal), found as in a seal without identities, by path and, for the lane's tree (`on`, else None), by
    branch or as the tree it was moved from. A record with an identity is another tree's and is never taken."""
    ids, others = old["ids"], old.get("others")
    trees = [t for t in trees_of(old) if ids.get(t.get("path")) is None]
    found = next((t for t in trees if t.get("path") == str(where)), None)
    if found is None and on:
        found = next((t for t in trees if t.get("on") == on), None)
        if found is None and isinstance(others, dict) and str(where) in others and ids.get(str(where)) is None:
            found = {"status": others[str(where)]}
        found = found or moved_from(trees, entry)
    return found or {}


def first_named(entries, entry: dict, where: Path, on, own):
    """(seal entry, its record of the tree) the tree `where` is compared with once more: the first entry before the
    baseline `entry` that names it, by its `path` and never by the name the write list gives it; None without one. A
    tree the first seal does not name that stands on a branch item of this order (`on`, `own`) is the lane's tree,
    moved or put right by a reseal: it starts from that branch as the first seal holds it, or, on a branch that seal
    does not hold, from where it left the sealed commits (fork_point). So does a tree the entry names at another path.
    What was dirty then is read from the entry's record of the same tree (same_tree, or unread_tree when the seal could
    not read its identity) and of no other; a seal without identities gives the record of its path, or of the tree it
    was moved from (moved_from)."""
    me = tree_id(where)
    for n, old in enumerate(entries):
        if old is entry:
            break
        trees, same, lane = trees_of(old), same_tree(old, where, me), n == 0 and on in own
        if same == {}:
            same = unread_tree(old, where, on if lane else None, entry)
        found = next((t for t in trees if t.get("path") == str(where)), None)
        if found is None and (lane or same and "path" in same):
            tips, others = (old[k] if isinstance(old.get(k), dict) else {} for k in ("branches", "others"))
            found = next((t for t in trees if on and t.get("on") == on), None)
            if found is None:
                was = same if same is not None else {} if str(where) in others else moved_from(trees, entry)
                found = {"head": tips.get(on), "base": was.get("head"),  # base: one more commit fork_point starts from
                         "status": others.get(str(where), was.get("status"))}
        if found is not None:
            return old, found if same is None else {**found, "status": same.get("status")}
    return None


def left_since(where: Path, start, sealed_status, at: str):
    """(committed, not committed): the paths the tree holds otherwise now than at `start` with `sealed_status`, in the
    commit `at` and in `git status`. It reads what is left and not the commits between, so a rewritten branch has an
    answer too and a path put back is not in it. A path dirty at that seal and committed as it was is left out, but not
    a submodule pointer nor a path whose mode is another one (the seal holds no mode: a new file counts unless it is a
    plain one or a link). None when git cannot tell, or `start` is no commit id."""
    known = isinstance(start, str) and FULL_ID.fullmatch(start)
    left, now = tree_diff(where, start, at) if known else None, status_paths(where)
    if left is None or now is None:
        return None
    was = sealed_status if isinstance(sealed_status, dict) else {}
    same = {rel for rel, (old, new) in left.items() if rel in was and new != "160000"
            and (new in (old, "000000", "120000") or (old, new) == ("000000", "100644"))
            and head_state(where, rel, at) == was[rel]}
    return left.keys() - same, {rel for rel in now if rel not in was or file_state(where / rel) != was[rel]}


def brought(where: Path, start: str, at: str, paths, tips) -> dict:
    """{path: (name, commit)} of the `paths` that came to `at` with another branch, (name, commit) of `tips`: that
    branch changed the path between where it left `start` and the commit the tree took in, and `at` still holds it as
    it was there. What git cannot tell is not brought."""
    out, seen = {}, set()
    for name, tip in tips:
        point = git_out(where, "merge-base", at, tip) if len(out) < len(paths) else None
        if not point or point in seen:
            continue
        seen.add(point)
        base = git_out(where, "merge-base", start, point.strip())
        if not base or base == point:  # nothing of it is new since `start`
            continue
        came, since = tree_diff(where, base.strip(), point.strip()), tree_diff(where, point.strip(), at)
        if came is not None and since is not None:
            for rel in (paths & came.keys()) - since.keys() - out.keys():
                out[rel] = (name, point.strip())
    return out


def before_reseal(o: Order, entries, entry: dict, tree: str, k0: tuple, own, done) -> tuple:
    """(failures, notes) of X2 for a tree of a resealed order: the baseline moved with the reseal, so the tree is
    compared with the first seal that names it too (first_named, left_since), and a path outside the write list that
    changed before the last reseal fails like one that changed after it. It only adds failures; `done` are the paths
    the comparison with the baseline `entry` named. Compared are the trees that stand on a branch item of this order
    (`own`) and the linked worktrees of this repository; the main worktree on another branch is where the main session
    and other units work, and stays a `resealed:` line (reseal_changes). What another branch of the first seal brought
    (the integration branch merged in) is left out, each branch at its commit of the baseline, but never a branch the
    lane's tree stands on now or stood on at a seal (stood_on). `k0`: the path, HEAD id and branch X2 read."""
    where, at, ref = k0
    sealed = entry["trees"].get(tree) if isinstance(entry.get("trees"), dict) else None
    on = ref or (sealed.get("on") if isinstance(sealed, dict) else None)  # detached: the branch of the last seal
    on = on if isinstance(on, str) else None
    found = first_named(entries, entry, where, on, own)
    if found is None:
        return [], []
    root, here, common = git_path(where, "rev-parse", "--show-toplevel"), common_dir(o.top), common_dir(where)
    unread = None in (root, here, common)
    if not unread and (here != common or on not in own and (where == o.top or Path(root).resolve() != where)):
        return [], []
    first, was = found
    start = was["head"] if was.get("head") is not None else fork_point(where, was, first, at)[0]
    left = None if unread else left_since(where, start, was.get("status"), at)
    if left is None:
        return [(None, f"close: {tree}: cannot be checked (git cannot compare it with the first seal): close it again; "
                       f"when it says so again, the commit of that seal is gone: run its closure rows by hand, merge "
                       f"it by hand once they pass and give the order up with `dispatch close <order> --abandon "
                       f"--reason <text>`")], []
    committed, loose = left
    listed = list_items(o, fragments(o) + widened(o), [])[0].get(str(where), [])  # the sealed text's own widening lines
    area = o.area.resolve()
    area_rel = area.relative_to(o.top).as_posix() + "/" if tree == "." and area.is_relative_to(o.top) else None
    off = {rel for rel in (committed | loose) - done
           if not allowed_in(rel, listed) and not (area_rel and rel.startswith(area_rel))}
    if not off:
        return [], []
    held, last = (e["branches"] if isinstance(e.get("branches"), dict) else {} for e in (entries[0], entry))
    stood = stood_on(entries, entry, where, o.top) | {on}
    names = [b for b in sorted(held) if b not in own and b not in stood]
    tips = [(b, last[b]) for b in names if isinstance(last.get(b), str) and FULL_ID.fullmatch(last[b])]
    off -= brought(where, start, at, off - loose, tips).keys()
    if not off:
        return [], []
    others = []
    for name, frags in open_alongside(o, first):
        try:
            others.append((name, list_items(o, frags)[0].get(str(where), [])))
        except RESOLVE_ERRORS:  # as in tree_changes: no mask
            continue
    # a merge of a remote branch ahead of the local one still fails: this only finds the next step its line names
    refs = git_out(where, "for-each-ref", "--format=%(refname)%09%(objectname)", "refs/remotes") or ""
    refs = [ln[len("refs/remotes/"):].split("\t") for ln in refs.split("\n") if ln.count("\t") == 1]
    far = brought(where, start, at, off - loose, [(n, tip) for n, tip in refs if n.partition("/")[2] in names])
    step = f"add the next commit on top (or confirm the branch with `--sorted {on} --reason <text>`), " \
        if on in own else ""
    fails, notes = [], []
    for rel in sorted(off):
        owners = [name for name, paths in others if allowed_in(rel, paths)]
        if owners:
            notes.append(f"close: other open order {', '.join(owners)}: {tree}: {one_line(rel)}")
            continue
        way = "put it in the write list, or back as it was with a commit"
        if rel in far:
            name, commit = far[rel]
            local = name.partition("/")[2]
            way = (f"it came with {name}, which the local branch {local} did not hold at that seal; bring {local} up "
                   f"to {commit[:12]}")
        fails.append((f"{tree}:{rel}", one_line(
            f"close: {tree}: {rel} changed outside the write list before the last reseal: {way}, then run `dispatch "
            f"order <order> --reseal <reason>`, {step}and have the lane write its return again; or confirm the path "
            f"with `--sorted {tree}:{rel} --reason <text>`")))
    return fails, notes


def plain_name(text: str) -> bool:
    """A5: a branch name or a path the close may match exactly: no U+FFFD, no control or format character or line
    separator (tab and line feed included), no backslash, no space at either end (a Unicode space included; F6):
    the seal and X2 read some names lossily."""
    return REPLACEMENT not in text and "\\" not in text and text == text.strip() \
        and not any(unicodedata.category(c) in LINE_BREAKERS for c in text)


def record_ok(rec) -> bool:
    """True when a merge record line holds every key merge_order writes, each of its type."""
    return (isinstance(rec, dict)
            and all(isinstance(rec.get(k), str) and FULL_ID.fullmatch(rec[k]) for k in ("tip", "base", "merge"))
            and all(isinstance(rec.get(k), str) and rec[k]
                    for k in ("order", "area", "branch", "into", "tree", "common"))
            and Path(rec["order"]).name == rec["order"] and not rec["order"].startswith(".")
            and isinstance(rec.get("paths"), list) and all(isinstance(p, str) for p in rec["paths"])
            and type(rec.get("made_ns")) is int)


def done_line(line: bytes) -> bytes:
    """The done line that follows a record line (its bytes without the line feed) in `merges.jsonl` (F5)."""
    return json.dumps({"done": hashlib.sha256(line).hexdigest()}).encode("ascii")


def written_records(path: Path, ok=record_ok) -> tuple:
    """([record], lines not read) of the merge records file `path`: a record counts only as a line `ok` takes
    followed by its done line (F5); a last piece without a line feed (G2) and any other line that is no done line is
    one line not read. Raises OSError."""
    lines, out, broken = path.read_bytes().split(b"\n"), [], 0
    if lines.pop().strip():  # G2: only lines that end with a line feed are complete
        broken += 1
    for n, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            rec = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError, MemoryError):
            rec = None
        if isinstance(rec, dict) and set(rec) == {"done"}:
            continue  # the done line of the record above it
        if not ok(rec) or (lines[n + 1] if n + 1 < len(lines) else b"") != done_line(line):
            broken += 1
            continue
        out.append(rec)
    return out, broken


def merge_records(o: Order, entry: dict, here) -> tuple:
    """2.4: ([usable record], notes) of `merges.jsonl` beside the seals. A record is usable when its `common` is this
    repository's git common folder (`here`), it was made after this seal entry (`made_ns`), and its order is closed
    now (a closed marker naming it) and not abandoned. A line that is not such a record is skipped and counted in
    one note; a file that cannot be read is one note and no record. A record line counts only when the next line is
    its done line (done_line), which merge_order appends after the record line was written, synced and read back
    (F5): an append that failed half way is never read. A line that cannot be read at all, nested too deep for the
    reader included, is one line not read (F7)."""
    path = seal_dir(o) / MERGES
    if not path.exists() and not path.is_symlink():
        return [], []
    try:
        written, broken = written_records(path)
    except OSError:
        return [], ["close: main to sort: auto: the merge records cannot be read"]
    made, out = entry.get("made_ns"), []
    for rec in written:
        if here is None or rec["common"] != str(here) or type(made) is not int or rec["made_ns"] <= made:
            continue
        marker = seal_dir(o) / f"{rec['order']}.closed"
        closed = marker_of(marker) if marker.exists() else {}
        if closed.get("order") == rec["order"] and not closed.get("abandoned"):
            out.append(rec)
    return out, ([f"close: main to sort: auto: {broken} merge record lines not read"] if broken else [])


def gitlink(where: Path, rev, rel: str):
    """G8: True when `rel` is a submodule pointer (mode 160000) at commit `rev`, False when it is not, None when git
    cannot tell (U8: the caller names the path)."""
    if not rev:
        return None
    out = git_bytes(where, "--literal-pathspecs", "ls-tree", "-z", rev, "--", rel)
    return None if out is None else out.startswith(b"160000 ")


def same_checkout(where: Path, here) -> bool:
    """G4: True when the git toplevel read at `where` is `where` itself and its git common folder is `here` (this
    repository's): a stale worktree registration whose path another checkout took is not it."""
    top = git_path(where, "rev-parse", "--show-toplevel")
    return bool(top) and here is not None and Path(top).resolve() == Path(where) and common_dir(where) == here


def merged_way(where: Path, now, sealed: dict, ref, own, records, sealed_b=None) -> tuple:
    """A1 for one tree of the write list: ([[record, ...] per commit, newest first], None) when the seal entry
    records the branch the tree was on (`on`, a name plain_name takes), the seal's branch map holds that branch at
    the tree's sealed HEAD (`sealed_b`: a seal that read a branch moving between its reads confirms nothing, F3), the
    tree is on that branch now (`ref`, read once by X2), that branch is not a branch item of this order (`own`), and
    following first parents from the HEAD X2 read (`now`) reaches the sealed HEAD after one commit or more, each of
    them the `merge` of a usable record whose `base` and `tip` are its two parents exactly, whose `into` is that
    branch and whose `tree` is this tree. (None, why) otherwise; why holds fixed words and commit ids of 12
    characters only."""
    on, head = sealed.get("on"), sealed.get("head")
    if not isinstance(on, str) or not on:
        return None, "the seal entry records no branch of the tree"
    if not plain_name(on):
        return None, "the branch of the tree has a name the close does not match"
    if ref != on:
        return None, "the tree is not on the branch it was on at the seal"
    if on in own:
        return None, "the tree is on a branch of this order's write list"
    if not now or not isinstance(head, str):
        return None, "HEAD cannot be read"
    if not isinstance(sealed_b, dict) or sealed_b.get(on) != head:
        return None, "the seal read the branch at another commit than the tree"
    commit, way = now, []
    while commit != head:
        found = [r for r in records if r["merge"] == commit]
        if not found:
            return None, f"commit {commit[:12]} is not an engine merge"
        line = git_out(where, "rev-list", "--parents", "-n", "1", commit)
        if line is None:
            return None, "git rev-list failed"
        parents = line.split()[1:]
        hits = [r for r in found if [r["base"], r["tip"]] == parents and r["into"] == on and r["tree"] == str(where)]
        if not hits:
            return None, f"engine merge {commit[:12]} was recorded for other parents, another branch or another tree"
        way.append(hits)
        commit = parents[0]
    if not way:
        return None, "HEAD did not move since the seal"
    return way, None


def tree_changes(o: Order, entry: dict, amended: bool, others=(), records=(), entries=()) -> tuple:
    """X2: (failures, notes, info) of tracked paths, branches and worktrees against the seal entry. A failure is
    (key, line): `close --sorted <key>` confirms it (a branch name, a worktree path, `<tree>:<path>` or the tree for
    all its paths); a key of None (cannot be checked) is never confirmed. A change another open order's write list
    names (open_alongside) is a note `close: other open order <name>: ...`, not a failure; a path dirty at the seal
    and committed as it was is a note `close: main to sort: pre-seal: <tree>: <path>`. `entries`, the seal's, add the
    lines of before_reseal for a resealed order (no merge record explains those). Paths are printed through
    one_line. Each tree's HEAD id and branch are read once (K0) and only they are used. `info`: "auto" {failure
    index: (tree, record)} of the failures the usable merge `records` explain (A1 to A3, A5), "owner" {failure index:
    tree} of the path lines and the lines of a tree's branch moving, "why" {tree: reason} of the trees A1 does not
    stand for while there are usable records, "k0" {tree: (path, HEAD id, branch)}, "branches" the K2 value."""
    out, notes = [], []
    frags = fragments(o) + (widened(o) if amended else [])
    bad = []  # F5: a tree head or an item that cannot be resolved is a failure naming it, never a traceback
    listed, branch_items, worktree_items = list_items(o, frags, bad)
    out += [(None, f"close: write list item {one_line(x)} cannot be resolved") for x in dict.fromkeys(bad)]
    other_items = []
    for name, f in others:
        try:
            other_items.append((name, *list_items(o, f)))
        except (RuntimeError, OSError, ValueError):  # a path it names cannot be resolved (`~` of no user): no mask
            continue
    sealed_trees = entry.get("trees") if isinstance(entry.get("trees"), dict) else {}
    sealed_b = entry.get("branches") if isinstance(entry.get("branches"), dict) else {}
    values = [v for v in sealed_b.values() if isinstance(v, str)]
    area_rel = o.area.resolve().relative_to(o.top).as_posix() + "/" if o.area.resolve().is_relative_to(o.top) else None
    now_b = branches(o.top)
    if now_b is None:
        out.append((None, "close: branches: cannot be checked (git for-each-ref failed)"))
    k0, places = {}, {}  # places: failure index -> (tree, path) of a path line, or the branch of a `moved` line
    lanes = {}  # failure index -> the path of a `worktree <path> is new` line (G1)
    unwhole = set()  # the trees whose path names X2 did not read whole (F6)

    def path_line(tree, where, rel):
        if allowed_in(rel, listed.get(str(where), [])):
            return
        if tree == "." and area_rel and rel.startswith(area_rel):  # the area folder is X1's
            return
        owners = [n for n, paths, _, _ in other_items if allowed_in(rel, paths.get(str(where), []))]
        if owners:
            notes.append(f"close: other open order {', '.join(owners)}: {tree}: {one_line(rel)}")
        else:
            places[len(out)] = (tree, rel)
            out.append((f"{tree}:{rel}", f"close: {tree}: {one_line(rel)} changed outside the write list"))
    trees = []
    for tree, _ in frags:
        if tree not in trees and tree not in bad:  # a tree head that cannot be resolved failed above
            trees.append(tree)
    for tree in trees:
        where = tree_path(o, tree)
        sealed = sealed_trees.get(tree) if isinstance(sealed_trees.get(tree), dict) else {}
        head = sealed.get("head")
        if git_out(where, "rev-parse", "--show-toplevel") is None:
            out.append((None, f"close: {tree}: cannot be checked ({'tree is gone' if head else 'not a tree'})"))
            continue
        now = git_out(where, "rev-parse", "--verify", "-q", "HEAD")
        now = now.strip() if now and FULL_ID.fullmatch(now.strip()) else None
        if now is None and git_out(where, "rev-list", "-n", "1", "--all") != "":
            # T3: a HEAD that could not be read in a repository with commits (a time-out, a failed git) is never
            # read again as a later HEAD; only a repository without any commit goes on as before
            out.append((None, f"close: {tree}: cannot be checked (HEAD cannot be read)"))
            continue
        k0[tree] = (where, now, branch_of(where))
        at = now or "HEAD"  # a repository without commits: git reads HEAD and fails there as before
        start = head
        if not head:
            start, why = fork_point(where, sealed, entry, at)
            if start is None:
                out.append((None, f"close: {tree}: cannot be checked ({why})"))
                continue
        paths, pre, why, lossy = changed_since(where, start, sealed.get("status") if head else {},
                                               values + ([sealed["base"]] if isinstance(sealed.get("base"), str)
                                                         else []), at)
        if lossy:
            unwhole.add(tree)  # F6: no path line of this tree is confirmed on its own
        if paths is None:
            out.append((None, f"close: {tree}: cannot be checked ({why})"))
            continue
        for rel in sorted(paths):
            path_line(tree, where, rel)
        notes += [f"close: main to sort: pre-seal: {tree}: {one_line(rel)}" for rel in sorted(pre)
                  if not allowed_in(rel, listed.get(str(where), []))]
        late, late_notes = before_reseal(o, entries, entry, tree, k0[tree], branch_items, paths)
        out += late
        notes += late_notes
    sealed_others = entry.get("others") if isinstance(entry.get("others"), dict) else {}
    unread_trees = set()  # worktree paths git gave in bytes that are not UTF-8 (G5): nothing confirmed on them
    now_list = worktrees(o.top, unread_trees)
    if now_list is None:
        out.append((None, "close: worktrees: cannot be checked (git worktree list failed)"))
        sealed_others = {}
    now_trees = set(now_list or [])
    for path in sorted(sealed_others):  # worktrees outside the write list: their changes not committed
        owners = [n for n, _, _, items in other_items if path in items]
        if path not in now_trees:
            if owners:
                notes.append(f"close: other open order {', '.join(owners)}: worktree {path} is gone")
            else:
                out.append((path, f"close: worktree {path} is gone outside the write list"))
            continue
        now = status_paths(Path(path))
        if now is None or not isinstance(sealed_others[path], dict):
            out.append((None, f"close: worktree {path}: cannot be checked (git status failed)"))
            continue
        for rel in sorted(now | set(sealed_others[path])):
            if rel in sealed_others[path] and file_state(Path(path) / rel) == sealed_others[path][rel]:
                continue
            owners = [n for n, paths, _, _ in other_items if allowed_in(rel, paths.get(path, []))]
            if owners:
                notes.append(f"close: other open order {', '.join(owners)}: {path}: {one_line(rel)}")
            else:
                out.append((f"{path}:{rel}", f"close: worktree {path}: {one_line(rel)} changed outside the write "
                                             f"list"))
    for name in sorted(set(sealed_b) | set(now_b or {})) if now_b is not None else []:
        before, after = sealed_b.get(name), now_b.get(name)
        if name in branch_items:
            want = [0, 0]
            for action in branch_items[name].split(" + "):
                m = re.fullmatch(r"(\S+) (\d+)" + re.escape(KO_WORDS["count"]), action.strip())
                if m:
                    want[0 if m.group(1) == KO_WORDS["commit"] else 1] += int(m.group(2))
            if after is None:
                out.append((name, f"close: branch {name} is gone, write list says {branch_items[name]}"))
                continue
            span = [f"{before}..{after}"] if before else [after, "--not", *sealed_b.values()]
            counts = [git_out(o.top, "rev-list", "--first-parent", "--count", flag, *span)
                      for flag in ("--no-merges", "--merges")]
            if any(c is None or not c.strip().isdigit() for c in counts):
                out.append((None, f"close: branch {name}: cannot be checked (git rev-list failed)"))
                continue
            got = [int(c.strip()) for c in counts]
            if got != want:
                out.append((name, f"close: branch {name} moved {sum(got)} commits ({got[1]} merges), write list "
                                  f"says {sum(want)} ({want[1]} merges)"))
        elif before != after:
            what = "is new" if before is None else "is gone" if after is None else "moved"
            owners = [n for n, _, items, _ in other_items if name in items]
            if owners:
                notes.append(f"close: other open order {', '.join(owners)}: branch {name} {what}")
            else:
                if what == "moved":
                    places[len(out)] = name
                out.append((name, f"close: branch {name} {what} outside the write list"))
    for path in sorted(now_trees - set(entry.get("worktrees") or []) - worktree_items):
        owners = [n for n, _, _, items in other_items if path in items]
        if owners:
            notes.append(f"close: other open order {', '.join(owners)}: worktree {path} is new")
        else:
            lanes[len(out)] = path
            out.append((path, f"close: worktree {path} is new outside the write list"))
    stood, why_not = {}, {}  # A1: tree -> the records on its way; tree -> why not, while there are usable records
    for tree, (where, now, ref) in k0.items() if records else ():
        sealed = sealed_trees.get(tree) if isinstance(sealed_trees.get(tree), dict) else {}
        way, why = merged_way(where, now, sealed, ref, branch_items, records, sealed_b)
        if way:
            stood[tree] = way
        else:
            why_not[tree] = why
    auto, owner, status_now = {}, {}, {}
    for i, place in places.items():
        if isinstance(place, tuple):  # A3: a path line of a tree A1 stands for
            tree, rel = place
            owner[i] = tree
            way = stood.get(tree)
            sealed_status = (sealed_trees.get(tree) or {}).get("status") if isinstance(sealed_trees.get(tree), dict) \
                else None
            if not way or tree in unwhole or not plain_name(rel) or not isinstance(sealed_status, dict) \
                    or rel in sealed_status:
                continue
            if tree not in status_now:
                status_now[tree] = status_paths(k0[tree][0])
            if status_now[tree] is None or rel in status_now[tree]:
                continue
            hit = next((r for hits in way for r in hits if rel in r["paths"]), None)
            if hit is None:
                continue
            links = [gitlink(k0[tree][0], rev, rel) for rev in (k0[tree][1], hit["base"])]
            if None in links:  # U8: a lookup that failed is told apart from a submodule pointer
                notes.append(f"close: main to sort: auto: {tree}: {one_line(rel)}: whether it is a submodule pointer "
                             f"cannot be read (git ls-tree failed); its line is not confirmed")
            elif not any(links):  # G8: a submodule pointer is never confirmed
                auto[i] = (tree, hit, rel, tree)
            continue
        for tree, (_, now, ref) in k0.items():  # A2: the line of the branch a tree A1 stands for is on, moving
            sealed = sealed_trees.get(tree) if isinstance(sealed_trees.get(tree), dict) else {}
            if place in (ref, sealed.get("on")):
                owner.setdefault(i, tree)
            # F3: the move is from the sealed branch value (merged_way: the tree's sealed HEAD) to the end of the way
            if tree in stood and ref == place and plain_name(place) and (now_b or {}).get(place) == now:
                auto[i] = (tree, stood[tree][0][0], None, tree)
                break
    here = common_dir(o.top)
    # Q1: a lane line leans on the target tree whose way holds its record; the close reads that tree again at its end
    ways = [(tree, r) for tree, way in stood.items() for hits in way for r in hits]
    for i, path in lanes.items():  # G1: the new worktree of a merged order, at the tip its record merged, clean
        if path in unread_trees or not ways:
            continue
        for target, rec in ways:
            closed = marker_of(seal_dir(o) / f"{rec['order']}.closed")
            item = closed.get("branches", {}).get(rec["branch"]) if isinstance(closed.get("branches"), dict) else None
            if not isinstance(item, dict) or item.get("tree") != path:
                continue
            head = git_out(Path(path), "rev-parse", "--verify", "-q", "HEAD")
            if head and head.strip() == rec["tip"] and status_paths(Path(path), submodules=True) == set() \
                    and same_checkout(Path(path), here):  # Q2: this repository's checkout at that root
                auto[i] = (None, rec, path, target)
                break
    k2 = {}
    roots = set(now_list or []) - unread_trees  # F2: a tree of the marker is a worktree root git lists
    for name in branch_items:  # K2: from the tips and the trees read above, never read again
        tip = now_b.get(name) if now_b else None
        tip = tip if isinstance(tip, str) and FULL_ID.fullmatch(tip) else None
        held = [where for where, now, ref in k0.values() if tip and ref == name and now == tip
                and str(where) in roots and same_checkout(where, here)]
        tree = str(held[0]) if len(held) == 1 else None
        k2[name] = {"tip": tip, "tree": tree, "paths": list(listed.get(tree, [])) if tree else []}
    return out, notes, {"auto": auto, "owner": owner, "why": why_not, "k0": k0, "branches": k2}


def basis_now(k2: dict) -> dict:
    """U1 (T1): the K2 value as the marker records it, read again after the rows ran, right before the marker is
    written: a tree whose `git status` names a tracked path not committed (`uncommitted`), or that holds a file git
    neither tracks nor ignores (`untracked`), or that cannot be read for either, is not what its tip holds, and a
    branch no longer at its tip or no longer the tree's own has moved: `tip` is null then, so `dispatch merge` has
    no basis. Each tree's status is read first, its branch and tip after it."""
    out = {}
    for name, item in k2.items():
        out[name] = item = dict(item)
        if not item["tree"] or not item["tip"]:
            continue
        where = Path(item["tree"])
        dirty = git_bytes(where, "status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignore-submodules=none")
        loose = git_bytes(where, "ls-files", "-z", "--others", "--exclude-standard")
        if dirty is None or dirty:
            item.update(tip=None, uncommitted=True)
        if loose is None or loose:
            item.update(tip=None, untracked=True)
        if item["tip"] and (branch_of(where) != name or branch_tip(where, name) != item["tip"]):
            item["tip"] = None
    return out


def reseal_changes(o: Order, first: dict, last: dict) -> list:
    """`close: main to sort: resealed: ...` lines: what differs between the seal's first entry and its baseline
    (tree HEADs, the git status content of each tree, branches, worktrees and the status content of the other
    worktrees, area files). A commit shows as the two HEADs only: before_reseal names the paths of the lane's tree."""
    if first is last:
        return []
    out = []
    t0, t1 = first.get("trees") or {}, last.get("trees") or {}
    for tree in sorted(set(t0) | set(t1)):
        a, b = (t0.get(tree) or {}).get("head"), (t1.get(tree) or {}).get("head")
        if a != b:
            out.append(f"close: main to sort: resealed: tree {tree} HEAD {str(a)[:12]} -> {str(b)[:12]}")
        s0, s1 = (t0.get(tree) or {}).get("status") or {}, (t1.get(tree) or {}).get("status") or {}
        for rel in sorted(set(s0) | set(s1)):
            if s0.get(rel) != s1.get(rel):
                out.append(f"close: main to sort: resealed: {tree}: {one_line(rel)} changed")
    b0, b1 = first.get("branches") or {}, last.get("branches") or {}
    for name in sorted(set(b0) | set(b1)):
        if b0.get(name) != b1.get(name):
            out.append(f"close: main to sort: resealed: branch {one_line(name)} {str(b0.get(name))[:12]} -> "
                       f"{str(b1.get(name))[:12]}")
    w0, w1 = set(first.get("worktrees") or []), set(last.get("worktrees") or [])
    for path in sorted(w0 ^ w1):
        out.append(f"close: main to sort: resealed: worktree {one_line(path)} {'new' if path in w1 else 'gone'}")
    o0, o1 = first.get("others") or {}, last.get("others") or {}
    for path in sorted(set(o0) & set(o1)):
        s0 = o0[path] if isinstance(o0[path], dict) else {}
        s1 = o1[path] if isinstance(o1[path], dict) else {}
        for rel in sorted(set(s0) | set(s1)):
            if s0.get(rel) != s1.get(rel):
                out.append(f"close: main to sort: resealed: worktree {one_line(path)}: {one_line(rel)} changed")
    f0, f1 = first.get("files") or {}, last.get("files") or {}
    changes = dict(load_sibling("evidence_seal").compare(f0, f1))
    for p in sorted(set(changes) | (set(f1) - set(f0))):
        out.append(f"close: main to sort: resealed: {shown(o, p)} {changes.get(p, 'new')}")
    return out


def premise_changes(o: Order, first: dict, last: dict) -> list:
    """`close: main to sort: resealed: rules line ...` lines of a resealed order with a question file (question_items)
    whose first seal entry holds premise: the rules file lines the baseline entry `last` holds are read again
    (rules_layer.rule_cites with its rule-files, read_cite; its first CITES_PER_ORDER lines) and each one that reads
    differently now, or cannot be read now, is listed. A held line that starts with a byte order mark (a seal written
    while the mark stayed in a first line) reads the same as that line without the mark and the spaces after it.
    It only lists: the verdict stays with the held lines, nothing is written, and a field of another shape (a seal
    edited by hand) is read as empty."""
    if first is last or not question_items(o) or not isinstance(first.get("premise"), dict):
        return []
    rl = load_sibling("rules_layer")
    home = Path(o.home) if o.home is not None else Path.home()
    kept = last.get("premise") if isinstance(last.get("premise"), dict) else {}
    layer = kept.get("layer") if isinstance(kept.get("layer"), dict) else {}
    held = kept.get("cites") if isinstance(kept.get("cites"), list) else []
    held = [c for c in held
            if isinstance(c, dict) and isinstance(c.get("cite"), str) and isinstance(c.get("line"), str)]
    globs = layer.get("rule-files") if isinstance(layer.get("rule-files"), list) else []
    globs = tuple(g for g in globs if isinstance(g, str))
    out = []
    for entry in held[:CITES_PER_ORDER]:
        name = one_line(entry["cite"]).encode("utf-8", "backslashreplace").decode("utf-8")
        found = rl.rule_cites(entry["cite"], globs)
        if len(found) == 1 and found[0]["cite"] == entry["cite"] and found[0]["kind"] != "outside":
            got, why = rl.read_cite(o.top, home, found[0])
        else:
            got, why = None, "the seal no longer names it as a rules file line"
        if got is None:
            out.append(f"close: main to sort: resealed: rules line {name} cannot be read now ({one_line(why)})")
            continue
        same = got["line"] == entry["line"] or (entry["line"].startswith(chr(0xFEFF)) and got["line"] == entry["line"][1:].strip())
        if not same:
            out.append(f"close: main to sort: resealed: rules line {name} reads differently now than in the seal")
    if len(held) > CITES_PER_ORDER:
        out.append(f"close: main to sort: resealed: the seal holds more than {CITES_PER_ORDER} "
                   f"rules lines, only the first {CITES_PER_ORDER} were read again")
    return out


def row_command(body: str):
    m = re.fullmatch(r"`([^`]+)`", body.strip())
    try:
        return shlex.split(m.group(1)) if m else None
    except ValueError:
        return None


def missing_module(o: Order, tokens) -> str | None:
    """The test module file a run row names (`discover -p <file>`, `tests.<module>`) when its tree lacks it."""
    if not tokens:
        return None
    base = o.top / tokens[tokens.index("--directory") + 1] if "--directory" in tokens[:-1] else o.top
    wanted = []
    if "discover" in tokens:  # only the words after `discover` are unittest's (`uv run -p` names a python)
        after = tokens[tokens.index("discover") + 1:]

        def value(*names):
            return next((after[k + 1] for k, t in enumerate(after[:-1]) if t in names), None)
        pattern = value("-p", "--pattern")
        if pattern is not None:
            wanted.append((base / (value("-s", "--start-directory") or "."), pattern))
    for t in tokens:
        mm = re.fullmatch(r"tests\.(test_\w+)(?:\..*)?", t)
        if mm:
            wanted.append((base / "tests", f"{mm.group(1)}.py"))
    for folder, pattern in wanted:
        if not glob.glob(str(folder / pattern)):
            return pattern
    return None


def run_command(tokens, cwd: Path, timeout: int):
    """(exit code, stdout, stderr) or None when the command timed out. At the limit its process group gets SIGTERM
    (so a test runner can stop the files it started in their own sessions), and SIGKILL TERM_GRACE seconds later
    when it is still running. Raises OSError when it cannot start."""
    proc = subprocess.Popen(tokens, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            start_new_session=(os.name == "posix"))
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name != "posix":
            proc.kill()
            proc.communicate()
            return None
        for sig, wait in ((signal.SIGTERM, TERM_GRACE), (signal.SIGKILL, TERM_GRACE)):
            try:
                os.killpg(proc.pid, sig)
            except OSError:  # the group is gone already
                pass
            try:
                proc.communicate(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
        else:  # a process of another session still holds the pipes: stop reading them
            for pipe in (proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
        return None
    return proc.returncode, out, err


def last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:80] if lines else ""


def judge_run(expect: str, code: int, out: str, err: str) -> tuple:
    """(passed, detail) of a run row's result against its expectation."""
    m = re.fullmatch(r"exit (\d+)", expect)
    if m:
        return code == int(m.group(1)), f"exit {code}"
    if expect == "OK" or expect.startswith("OK · Ran >= "):
        ran = re.search(r"^Ran (\d+) tests?\b", err, re.M)
        ok = code == 0 and last_line(err).startswith("OK")
        if expect != "OK":
            ok = ok and ran is not None and int(ran.group(1)) >= int(expect.rsplit(" ", 1)[1])
        return ok, f"exit {code} · " + (f"Ran {ran.group(1)}" if ran else last_line(err) or "no stderr")
    if expect.endswith(KO_WORDS["lines"]) and expect[:-len(KO_WORDS["lines"])].isdigit():
        count = len(out.splitlines())
        return code == 0 and count == int(expect[:-len(KO_WORDS["lines"])]), f"exit {code} · {count}{KO_WORDS['lines']}"
    want = expect[1:-1] if expect.startswith("`") and expect.endswith("`") else expect
    got = out.strip()
    ok = code == 0 and (got == want if not want.isdigit() else got.isdigit() and int(got) == int(want))
    return ok, f"exit {code} · {got.splitlines()[0][:80] if got else 'no stdout'}"


def verdict_check(o: Order, text: str, used=None, triage=None, tips=None, triaged=None) -> tuple:
    """(passed, detail) of X5 for the verdict path `text`: the ledger's last round of the family must be the latest
    file now (ledger_match) and hold H 0. The verdict a ledger row confirms is added to `used` as (path, round,
    sha256). With `triage` (the value of `close --triage`, for the second judgment's row) triage_check judges its H."""
    path = under_top(o, text)
    last = latest(path)
    if last is None:
        return False, f"{shown(o, path)}: missing"
    why, top_row, digest = ledger_match(o, last)
    if why:
        return False, f"{shown(o, last)}: {why}"
    if used is not None:
        used.append((shown(o, last), top_row[1], digest))
    if triage is not None:
        return triage_check(o, last, top_row, digest, triage, tips or {}, triaged)
    if top_row[2] != 0:
        return False, f"{shown(o, last)}: H {top_row[2]}"
    return True, f"{shown(o, last)}: H 0 (round {top_row[1]} in the ledger)"


def triage_of(text: str) -> tuple | None:
    """(round, [(commit or TD number, H number, class or None)]) of a `--triage` value `r<n>:<commit or TD-n>=<H
    numbers>[,...]`: numbers and ranges joined by `+` (`H1-H4+H6`), `/stall` or `/doc` after one number. None for any
    other text; a number given twice is left for triage_check to name."""
    head = re.fullmatch(r"r([1-9][0-9]{0,5}):(.+)", text)
    out = []
    for part in head.group(2).split(",") if head else ():
        to, _, ids = part.strip().partition("=")
        for m in map(TRIAGE_IDS.fullmatch, ids.split("+")):
            if not TRIAGE_TO.fullmatch(to) or not m or int(m.group(2) or m.group(1)) < int(m.group(1)):
                return None
            out += [(to, f"H{n}", m.group(3)) for n in range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1)]
    return (int(head.group(1)), out) if out else None


def judge_row(o: Order, body: str) -> bool:
    """True when the verdict row body names the order's own second-judgment verdict."""
    m, judge = re.match(r"`([^`]+)`", body), verdict_paths(o).get("judge")
    return m is not None and judge is not None and under_top(o, m.group(1)).resolve() == judge.resolve()


def triage_shut(folder: Path, given) -> str | None:
    """Why `close --triage` is not open for an order in `folder` (`given`: `--home`), None when it is: the project's
    second-judgment lane is the outside review tool, the user layer of the account's home (never of HOME or `--home`)
    holds one line `judge-triage: on` in `## review-rounds`, and the Bash guard refuses a command that writes that
    line, so no session opens it itself. What cannot be read keeps it shut. It reads no order, so the close asks it
    before it touches the closed marker."""
    try:
        rl, home = load_sibling("rules_layer"), load_sibling("review_exempt").account_home()
        if home is None or (given is not None and Path(given).resolve() != Path(home).resolve()):
            return "--home is not the account's home, the only place its setting is read from"
        top = Path(rl.describe_paths(folder, given, main_worktree=True)["toplevel"])
        if rl.second_judgment_here(top, given)[0] != rl.SECOND_JUDGMENT_OUTSIDE:
            return (f"only a second judgment of the outside review tool is sorted (`## second-judgment` of the project "
                    f"layer, `lane: {rl.SECOND_JUDGMENT_OUTSIDE}`)")
        layer = Path(home) / ".claude" / rl.NEW_NAME
        lines = [(k, raw) for k, raw, _ in rl.section_lines(layer, "review-rounds")
                 if k.lower().replace("_", "-") == TRIAGE_KEY] if layer.is_file() else []
        guard = load_sibling("hook_read").settings_hit("Bash", {"command": TRIAGE_WRITE}, layer.parent, str(top))
        later = "it opens once the Bash guard refuses a command that writes that line"
        if lines != [(TRIAGE_KEY, "on")]:
            return (f"it is off: the user opens it by hand with one line `{TRIAGE_KEY}: on` in `## review-rounds` of "
                    f"~/.claude/{rl.NEW_NAME}"
                    + (f"; in this version that line does not open it yet: {later}" if guard is None else ""))
        if guard is None:
            return (f"in this version the line `{TRIAGE_KEY}: on` does not open it yet: {later}, so that no session "
                    f"writes it itself; until then the second judgment needs a round with H 0")
    except Exception as exc:  # fail-closed: whether it is open is not known
        return f"whether it is open cannot be read ({type(exc).__name__})"
    return None


def triage_source(last: Path, digest: str) -> str | None:
    """None when the cross-verify runner's ledger of the verdict file `last` (review_rounds.outside_judge_problem maps
    the names) holds a completed stage 1 answer with its sha256 `digest`: the outside review tool gave it, whatever
    lane the project names now. Else why not."""
    rr, xv = load_sibling("review_rounds"), load_sibling("cross_verify_run")
    named = re.fullmatch(r"(.+)-verdict(?:\.r([1-9][0-9]*))?\.md", last.name)
    stem = named.group(1) + (f"-r{named.group(2)}" if named.group(2) else "") if named else last.stem
    area = last.parent / rr.XV_AREA
    ledger = xv.ledger_file(area, stem)
    try:
        records = xv.ledger_read(area, stem) if ledger.is_file() and not ledger.is_symlink() else []
    except xv.LedgerError:
        records = []
    if any(r.get("kind") == "attempt-end" and r.get("stage") == f"S{rr.XV_STAGE}" and r.get("lane") == xv.TOOL
           and r.get("outcome") == "completed" and r.get("answer_sha256") == digest for r in records):
        return None
    return (f"it is not an answer of the outside review tool: the runner's ledger {rr.XV_AREA}/{ledger.name} holds no "
            f"completed answer with its sha256; its H are fixed, and a next round says H 0")


def triage_field(line: str, word: str) -> int | None:
    """Where the value of the field `word:` starts in a finding line: the word stands at the head of a field (right
    after ` · `, a round tag between them allowed) outside quotation marks and backticks. None without one."""
    for m in re.finditer(rf" · (?:\[H [a-z ]+\] *)?{word}:", line):
        before = line[:m.start()]
        if all(before.count(a) == before.count(b) if a != b else before.count(a) % 2 == 0 for a, b in TRIAGE_QUOTES):
            return m.end()
    return None


def triage_weight(line: str, mark) -> tuple:
    """(True when the H of `line` goes to the backlog only on the user's answer, why the class `mark` the main session
    gave is refused or None). The one reader of what is light, and it knows one closed form: the line holds the word
    `class:` once, in any spelling (TRIAGE_CLASS), as a field (triage_field), and all the text from there to the next
    `origin:`, less the spaces, commas, full stops and ` ·` at its end, is a word of TRIAGE_LIGHT. A line that holds
    `regress:` or `quote:` in any spelling (TRIAGE_BESIDE) is not that form: its text may cite another line's class. A
    mark is for a line with a `regress:` field, plainly spelled, and no word `class:`. Everything else is not light."""
    classes = len(TRIAGE_CLASS.findall(line))
    if mark:
        good = classes == 0 and triage_field(line, "regress") is not None
        return not good, None if good else (f"/{mark} names the class of a line with a `regress:` field and no "
                                            f"`class:` only")
    at = triage_field(line, "class") if classes == 1 and not TRIAGE_BESIDE.search(line) else None
    m = re.match(r"(.*?)(?<![A-Za-z0-9_-])origin:", line[at:]) if at is not None else None
    return m is None or m.group(1).rstrip(" ,.·").lstrip(" ") not in TRIAGE_LIGHT, None


def triage_debt(o: Order, td: str, number: str, verdict: str) -> tuple:
    """(the impact of the area's open debt line `td`, None) when the line carries the H `number` of `verdict`: it was
    written by `records debt`, names the H and a `Basis:`, has an impact of TRIAGE_IMPACTS and that verdict as its
    source. Else (None, why)."""
    text = read_text_or_none(o.area / PAIR[1])
    if text is None:
        return None, f"{PAIR[1]} cannot be read"
    hits = [m for m in map(DEBT_LINE.fullmatch, text.splitlines()) if m and int(m.group(2)) == int(td[3:])]
    if any(m.group(1) != " " for m in hits):
        return None, "it is resolved; name the commit that fixed the finding"
    if len(hits) != 1:
        return None, f"{PAIR[1]} holds {len(hits)} open lines of it, not one"
    if len(re.findall(r"\u2014\s*Impact\s*:", hits[0].group(3))) > 1:  # which one `records debt` wrote is not known
        return None, "it holds more than one `Impact:`; write it again with `records debt`"
    tail = DEBT_TAIL.fullmatch(hits[0].group(3))
    if not tail:
        return None, "it is not a line `records debt` wrote"
    body, impact, source = tail.group(1), tail.group(2).strip(), tail.group(3).strip()
    if not re.search(rf"(?<![A-Za-z0-9]){number}(?![A-Za-z0-9])", body):
        return None, f"its text does not name {number}"
    if not re.search(r"(?<!\S)Basis:(?:(?!Priority:)\W)*(?!Priority:)\w", body):  # a word of its own, with a value
        return None, "its text gives no `Basis:`"
    if impact not in TRIAGE_IMPACTS:
        return None, f"Impact: {one_line(impact)}; only {' or '.join(TRIAGE_IMPACTS)} goes to the backlog, else fix it"
    if source != verdict:
        return None, f"Source: {one_line(source)}, not {verdict}"
    return impact, None


def triage_commit(o: Order, name: str, judged: str, tips: dict) -> tuple:
    """(the full id, None) of the commit `name` that fixed an H of the verdict recorded at `judged`: it is on a branch
    tip the close read (`tips`), was made after that record, and the last round of the first review, with H 0, was
    recorded after it. The same second is not after. Else (None, why)."""
    full = (git_out(o.top, "rev-parse", "--verify", "-q", f"{name}^{{commit}}") or "").strip()
    if not FULL_ID.fullmatch(full) or not full.startswith(name):  # a branch of that name is not the commit
        return None, "no such commit"
    if not any(b.get("tip") and git_quiet(o.top, "merge-base", "--is-ancestor", full, b["tip"]) == 0
               for b in tips.values()):
        return None, "it is on no branch of the write list"
    try:
        seconds = int(git_out(o.top, "log", "-1", "--no-show-signature", "--format=%ct", full) or "")
        made = datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # as the ledger writes it
    except (ValueError, OverflowError, OSError):
        return None, "its time cannot be read"
    if made <= judged:
        return None, f"it was not made after the verdict was recorded ({made}, the record {judged})"
    first = latest(verdict_paths(o)["first"])
    why, row, _ = ledger_match(o, first) if first is not None else ("missing", None, None)
    if why or row[2] != 0 or row[6] <= made:
        return None, ("the last round of the first review is not one with H 0 recorded after it: record one after that "
                      "commit, and when the round is refused take the way its refusal names (the exemption question, a "
                      "cap the user raises, the standing structure review)")
    return full, None


def spans(ids) -> str:
    """`H1-H4 H6` for the H numbers `ids`."""
    runs = []
    for n in sorted(int(i[1:]) for i in ids):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return " ".join(f"H{a}" if a == b else f"H{a}-H{b}" for a, b in runs)


def triage_check(o: Order, last: Path, row: tuple, digest: str, triage: tuple, tips: dict, triaged: dict) -> tuple:
    """(passed, detail) of the second-judgment verdict `last` (its ledger row and sha256) sorted by `triage`
    (triage_of): each H of its numbered lines goes once to the commit that fixed it (triage_commit) or to a debt line
    (triage_debt), and an H that is not light (triage_weight) goes to the backlog only on the user's answer to the
    question of its own key. The verdict is one the outside review tool gave (triage_source). `triaged` takes what the
    closed marker holds of it. The engine does not know whether a commit fixed the finding, nor whether a class the
    main session named is right."""
    name, rnd, h = shown(o, last), row[1], row[2]

    def no(why):
        return False, f"{name}: H {h} (round {rnd}); --triage: {why}"
    if h == 0:
        return no("H 0 has nothing to sort; close it without --triage")
    if triage[0] != rnd:
        return no(f"it sorts round {triage[0]}, and the ledger's last round is {rnd}")
    foreign = triage_source(last, digest)
    if foreign:
        return no(foreign)
    try:
        data = last.read_bytes()
        text = data.decode("utf-8") if hashlib.sha256(data).hexdigest() == digest else None
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None:
        return no("the verdict cannot be read as it was recorded")
    ids = load_sibling("cross_verify_run").finding_ids
    found = [(i, line) for line in text.split("\n") for i in ids(line) if i.startswith("H")]
    lines, given = dict(found), [i for _, i, _ in triage[1]]
    if len(found) != h or len(lines) != h:
        way = "give the order up with dispatch close <order file> --abandon --reason <text>"
        if (seal_dir(o) / f"{o.name}.closed").exists():  # `--abandon` refuses an order closed before
            way = (f"the order was closed before, so record a next round of the second judgment and close again, or give "
                   f"it up with the registry row: {ENTRY} records add {shlex.quote(str(o.top))} {o.area.name} {o.name} "
                   f"Superseded '<summary>'")
        return no(f"its numbered H lines ({', '.join(i for i, _ in found) or 'none'}) are not the {h} H of the ledger, "
                  f"so they cannot be sorted; {way}")
    wrong = [f"{i} is not in the verdict" for i in dict.fromkeys(given) if i not in lines]
    wrong += [f"{i} is {f'sorted {given.count(i)} times' if i in given else 'not sorted'}" for i in lines
              if given.count(i) != 1]
    if wrong:
        return no("; ".join(wrong))
    commits, debts, impacts, classes, read, answered, heavy = {}, {}, {}, {}, {}, [], []
    for to, i, mark in sorted(triage[1], key=lambda item: int(item[1][1:])):
        weighs, why = triage_weight(lines[i], mark)
        if not why and to.startswith("TD-"):
            impacts[to], why = triage_debt(o, to, i, last.name)
            why = why and f"{to}: {why}"
            if not why and weighs:
                key = f"{o.name}-judge-open-{i}"
                said = exempt_check(o.top, key, rnd)
                why = said and (
                    f"its line does not say a stall or a document mismatch alone ({one_line(lines[i])[:120]}): fix it "
                    f"and name the commit, or ask the user in a question dialog of its own (AskUserQuestion) whose "
                    f"question says that this finding is left as it is and names `{key}` and `round {rnd}`, first "
                    f"option labeled exactly `Run round {rnd} once`; only on that answer run `{ENTRY} exempt-record "
                    f"{shlex.quote(str(o.top))} --key {key} --round {rnd} --quote \"Run round {rnd} once\" --session "
                    f"<session id> --require-key-in-question`, then close again (the exempt check says: {said})")
                answered += [] if why else [i]
            debts.setdefault(to, []).append(i)
        elif not why:
            full, why = read[to] = read.get(to) or triage_commit(o, to, row[6], tips)
            why = why and f"{to[:12]}: {why}"
            commits.setdefault(full, []).append(i)
            heavy += [i] if weighs else []
        if why:
            wrong.append(f"{i}: {why}")
        if mark:
            classes[i] = mark
    if wrong:
        return no("; ".join(wrong))
    triaged.update(verdict=name, round=rnd, sha256=digest, commits=commits, debts=debts, classes=classes,
                   answered=answered)

    def note(i):
        return i + (f" as {classes[i]}" if i in classes else " the user's answer" if i in answered else "")
    parts = [f"{name}: H {h} (round {rnd})"]
    for full, held in commits.items():
        more = [f"heavy {spans(i for i in held if i in heavy) or 'none'}", *(note(i) for i in held if i in classes)]
        parts.append(f"{full[:12]}: {len(held)} ({'; '.join(more)})")
    if debts:
        parts.append("backlog: " + "; ".join(f"{to} {impacts[to]} ({', '.join(map(note, held))})"
                                             for to, held in debts.items()))
    return True, " · ".join(parts)


def return_problems(o: Order) -> list:
    """X4: the return file and its lines."""
    ret = o.area / f"{o.name}{RETURN_SUFFIX}"
    text = read_text_or_none(ret)
    if text is None:
        return [f"close: return lacks the file {shown(o, ret)}"]
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln[2:] if ln.startswith("- ") else ln for ln in lines]
    out = [f"close: return lacks {KO_LABELS[k]}" for k in ("decisions", "better")
           if not any(ln.startswith((KO_LABELS[k], CLOSING_ENGLISH[k])) for ln in lines)]
    for row in o.rows:
        m = ROW.match(row)
        if m and m.group(2) in ("run", "grep0", "files0") and \
                not any(re.match(rf"C{m.group(1)}(?!\d)", ln) for ln in lines):
            out.append(f"close: return lacks C{m.group(1)}")
    return out


def question_problems(o: Order, seal: dict, entry: dict) -> list:
    """X8: the question files (question_items) of an order whose first seal entry holds premise (an order sealed
    before this check is not asked for anything; a reseal does not change that), judged from the baseline entry
    `entry` alone: the cites are read with its rule-files and compared with the lines it holds, and no rules file
    is read again. Lines are read outside code fences. A cite the entry lists without its line is refused with the
    reason the entry holds for it; a cite the seal did not read because the order held CITES_PER_ORDER cites (that
    reason), or a cite the entry lacks whose place once the order text holds it (the number of cites of the entry,
    plus the cites the entry lacks that come before it in the question files, each counted once) is CITES_PER_ORDER
    or more, is refused with that bound, since a reseal does not read it either."""
    subject = isinstance(seal["entries"][0].get("premise"), dict)
    if not subject:
        return []
    rl = load_sibling("rules_layer")
    kept = entry.get("premise") if isinstance(entry.get("premise"), dict) else {}
    layer = kept.get("layer") if isinstance(kept.get("layer"), dict) else {}
    cites = kept.get("cites") if isinstance(kept.get("cites"), list) else []
    files = layer.get("rule-files") if isinstance(layer.get("rule-files"), list) else []
    files = tuple(g for g in files if isinstance(g, str))  # a field of another shape is read as empty
    by_cite = {c["cite"]: c for c in cites
               if isinstance(c, dict) and isinstance(c.get("cite"), str) and isinstance(c.get("line"), str)}
    unread = {c["cite"]: c["reason"] for c in cites
              if isinstance(c, dict) and isinstance(c.get("cite"), str) and not isinstance(c.get("line"), str)
              and isinstance(c.get("reason"), str)}
    new_slot = {}  # cites the seal lacks, each with the place it takes once the order text holds it
    rule_head, keep_head, act_head = KO_LABELS["rule_line"], KO_LABELS["keep_type"], KO_LABELS["act_type"]
    out = []
    for path in question_items(o):
        name = path.relative_to(o.top).as_posix() if o.top in path.parents else str(path)
        if not path.is_file():
            out.append(f"close: question: {name} is in the write list but does not exist")
            continue
        text = read_text_or_none(path)
        if text is None:
            out.append(f"close: question: {name} cannot be read")
            continue
        lines = text.splitlines()
        lines = [ln.strip() for ln, fenced in zip(lines, rl.fence_flags(lines)) if not fenced]
        lines = [ln[2:].lstrip() if ln.startswith("- ") else ln for ln in lines]
        shown_by_cite, keep_lines, act_lines = {}, [], []
        for ln in lines:
            if ln.startswith(rule_head):
                m = re.match(r"\s*`([^`]+)`[^「]*「(.*)」", ln[len(rule_head):])
                found = rl.rule_cites(m.group(1), files) if m else []
                if len(found) == 1:
                    shown_by_cite.setdefault(found[0]["cite"], []).append(m.group(2))
            elif ln.startswith(keep_head) and ln[len(keep_head):].strip():
                keep_lines.append(ln)
            elif ln.startswith(act_head) and ln[len(act_head):].strip():
                act_lines.append(ln)
        cited = False
        for cite_info in rl.rule_cites(text, files):
            cite = cite_info["cite"]
            if cite_info["kind"] == "outside":
                out.append(f"close: question: {name}: {cite} is outside the closed list")
                continue
            cited = True
            held = by_cite.get(cite)
            if held is None:
                why = unread.get(cite)
                slot = new_slot.setdefault(cite, len(cites) + len(new_slot)) if why is None else 0  # the place the cite takes once the order text holds it
                if slot >= CITES_PER_ORDER or (why or "").startswith("too many citations in the order"):  # a reseal cannot help here
                    out.append(f"close: question: {name}: {cite} was not read at the seal (a seal reads at most "
                               f"{CITES_PER_ORDER} citations of an order); leave this cite out of the question file")
                    continue
                if why is not None:  # the seal lists this cite without its line, with the reason it was not read
                    said = one_line(why)  # a seal edited by hand cannot start another line
                    said = said.encode("utf-8", "backslashreplace").decode("utf-8")  # a seal edited by hand may hold a character the output cannot write
                    out.append(f"close: question: {name}: {cite} was not read at the seal ({said}); "
                               f"fix that cause and reseal, or leave this cite out of the question file")
                    continue
                out.append(f"close: question: {name}: {cite} was not read at the seal; cite it in the order and reseal")
                continue
            if not shown_by_cite.get(cite):
                out.append(f"close: question: {name}: {cite} has no {rule_head} line that shows it")
                continue
            for shown in shown_by_cite[cite]:
                if shown.strip() != held["line"].strip():
                    note = " (the text shown holds a byte order mark, the line read at the seal does not)" if chr(0xFEFF) in shown and chr(0xFEFF) not in held["line"] else ""
                    out.append(f"close: question: {name}: the text shown for {cite} is not the whole line read at "
                               f"the seal{note}")
                    break
        if cited:
            if not keep_lines or not act_lines:
                out.append(f"close: question: {name}: needs a {keep_head} line and a {act_head} line (what the rule "
                           f"line protects, what the action touches)")
    return out


def live_ok(row) -> bool:
    """True when a line of the live ledger holds what live_check and live_record read, each of its type."""
    return (isinstance(row, dict)
            and all(isinstance(row.get(k), str) for k in ("order", "area", "commit", "sha256", "copy"))
            and FULL_ID.fullmatch(row["commit"]) is not None
            and all(type(row.get(k)) is int and row[k] >= 0 for k in ("green", "red", "unrun", "made_ns")))


def live_ledger(seals: Path) -> tuple:
    """([(line number, result)] of the live ledger in the seal folder `seals`, in the order written; the numbers of the
    lines that cannot be read). Raises OSError; no ledger is no result."""
    try:
        lines = load_sibling("devenv_state").regular_bytes(seals / LIVE_LEDGER).split(b"\n")
    except FileNotFoundError:
        return [], []
    found, bad = [], []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            row = None
        if n == len(lines) or not live_ok(row):  # a last piece without its line feed was not written whole
            bad.append(n)
        else:
            found.append((n, row))
    return found, bad


def live_results(o: Order) -> tuple:
    """live_ledger with the results of this order alone."""
    rows, bad = live_ledger(seal_dir(o))
    return [(n, row) for n, row in rows if (row["order"], row["area"]) == (o.name, str(o.area))], bad


def live_line(data: bytes) -> tuple:
    """(number of lines of a result file that read as a result line (LIVE_HEAD), the LIVE_LINE match of the only one
    or None). Raises UnicodeDecodeError."""
    found = [ln for ln in data.decode("utf-8").splitlines() if LIVE_HEAD.search(ln)]
    return len(found), LIVE_LINE.fullmatch(found[0].strip()) if len(found) == 1 else None


def live_faults(seals: Path, line: int, row: dict, count: int, where) -> list:
    """Why the result `row` (line `line` of the live ledger `where`) is not green for `count` scenarios; empty when it
    says red 0, unrun 0 and at least `count` green, and the copy of its result file is the file recorded and says the
    same. The one meaning of green: the close (live_check) and the install gate (live_commit) both ask here."""
    green, red, unrun = row["green"], row["red"], row["unrun"]
    why = ([f"green {green} < {count}"] if green < count else []) + ([f"red {red}"] if red else []) + (
        [f"unrun {unrun}"] if unrun else [])
    try:
        data = load_sibling("devenv_state").regular_bytes(seals / row["copy"])
        m = live_line(data)[1]
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            why.append("the result copy is not the file recorded")
        elif m is None or m.groups() != (row["order"], row["commit"], str(green), str(red), str(unrun)):
            why.append(f"line {line} of {where} does not say what the result copy says")
    except (OSError, UnicodeDecodeError) as exc:
        why.append(f"the result copy cannot be read ({type(exc).__name__})")
    return why


def live_commit(seals: Path, commit: str) -> str | None:
    """Why `commit` may not be installed by the live ledger in the seal folder `seals`, None when it may (hook_read.py,
    `## live-install`): the last result of each order that has one of that commit is green (live_faults) for the count
    in its line, and no line after it is unreadable, as live_check asks. No order file is read, so a reseal that asks
    for more scenarios after the result is not seen. Raises OSError for a ledger that cannot be read."""
    (rows, bad), last = live_ledger(seals), {}
    for n, row in rows:
        if row["commit"] == commit:
            last[row["order"], row["area"]] = n, row
    for line, row in last.values():
        late, count = [n for n in bad if n > line], row.get("k")
        why = [f"line {late[0]} of the ledger, after its last result, cannot be read"] if late else \
            live_faults(seals, line, row, count, "the ledger") if type(count) is int and count > 0 else \
            [f"line {line} of the ledger holds no count of scenarios"]
        if why:
            return f"order {one_line(row['order'])}: {' · '.join(why)}"
    return None if last else "no result of it is recorded"


def live_check(o: Order, branch: str, count: int, tip) -> tuple:
    """(passed, detail) of X9: the last live result recorded for this order at `tip`, the commit of `branch`, says red
    0, unrun 0 and at least `count` green, and the copy of its result file is the file recorded and says the same. The
    engine knows only what was reported (`recorded as reported`), not whether a session ran it."""
    where = shown(o, seal_dir(o) / LIVE_LEDGER)
    try:
        rows, bad = live_results(o)
    except OSError as exc:
        return False, f"the live ledger {where} cannot be read ({type(exc).__name__})"
    if tip is None:
        return False, f"branch {one_line(branch)} cannot be read"
    command = f"{ENTRY} dispatch live record {shlex.quote(shown(o, o.path))} <result file>"
    here = [(n, r) for n, r in rows if r["commit"] == tip]
    if not here:
        if rows:
            return False, f"record is of {rows[-1][1]['commit'][:12]}, tip is {tip[:12]}; {LIVE_AGAIN}: {command}"
        return False, f"no live record; run the scenarios at {tip[:12]}, then {command}"
    line, row = here[-1]
    late = [n for n in bad if n > line]
    if late:  # it may hold a later result of this commit
        return False, (f"line {late[0]} of {where}, after the last result of {tip[:12]}, cannot be read; record the "
                       f"result again: {command}")
    green, red, unrun = row["green"], row["red"], row["unrun"]
    copy, why = seal_dir(o) / row["copy"], live_faults(seal_dir(o), line, row, count, where)
    at = f"at {tip[:12]}; result copy {one_line(shown(o, copy))}"
    if why:
        return False, f"{' · '.join(why)} {at}; {LIVE_WAY_OUT if unrun else f'fix it, then {LIVE_AGAIN}'}"
    past = [f"{r['red']} at {r['commit'][:12]}" for _, r in rows[:rows.index((line, row))] if r["red"]]
    return True, (f"green {green} · red {red} · unrun {unrun} {at} (recorded as reported)"
                  + (f"; earlier red: {', '.join(past)}" if past else ""))


def live_record(path: Path, result: Path, home) -> tuple:
    """(exit code, lines) of `live record`: the one LIVE_LINE of the result file, for the tip the live row's branch is
    at now, appended to the live ledger with a copy of the file. A refusal is one `live: <reason>` line and exit 6
    (exit 3 for a ledger or copy that cannot be written) and writes nothing. A result covers every scenario: a sum
    below that of an earlier result of the commit is refused. Limit: two sessions that record at the same moment do
    not see each other's sums (no lock; one main session runs the engine's commands one after another)."""
    o = Order(path, home)
    check_header(o, [])

    def no(why, *more):
        return EXIT_FAIL, [f"live: {why}", *more]
    if o.name is None or o.area is None or o.path.resolve().parent != o.area.resolve():
        return no(f"the order file given is not <name>{ORDER_SUFFIX} in its area folder")
    elsewhere = repository_problem(o, Path.cwd())
    if elsewhere:
        return no(elsewhere)
    seal = read_seal(seal_dir(o) / f"{o.name}.json")
    if not isinstance(seal, dict):
        return no(f"no seal for {o.name}; dispatch it first" if seal is None else
                  f"seal of {o.name} cannot be read; report it to the user")
    if seal.get("area") != str(o.area):
        return no(f"seal of {o.name} belongs to {one_line(seal.get('area'))}")
    entry = baseline(seal)[0]
    texts = entry.get("texts") if isinstance(entry.get("texts"), dict) else {}
    sealed = next((t for k, t in texts.items() if Path(k) == o.path.resolve()), None)
    if o.text != sealed and not amended_only(sealed, o.text):
        return no(f"the order {o.name} changed after its seal; dispatch order --reseal <reason> it first")
    rows = live_rows(o)
    if len(rows) != 1 or None in rows[0]:
        return no(f"the order {o.name} has no live row; add - C<n> · live: `<branch>` → green >= <number of all "
                  f"scenarios> and dispatch order --reseal <reason> it")
    branch, count = rows[0]
    name = one_line(shown(o, result))
    try:
        data = load_sibling("devenv_state").regular_bytes(result)
        found, m = live_line(data)
    except (OSError, UnicodeDecodeError) as exc:
        return no(f"the result file {name} cannot be read ({type(exc).__name__})")
    ask = ("live: the session that ran the scenarios writes this one line in its result file (the main session does "
           "not write it):", LIVE_TEMPLATE.format(name=o.name))
    if found != 1:
        return no(f"{name} holds {found or 'no'} `Live result:` line{'s' if found else ''}, and takes one", *ask)
    if not m:
        return no(f"the `Live result:` line of {name} is not written as the engine reads it", *ask)
    if m.group(1) != o.name:
        return no(f"the result is of the order {one_line(m.group(1))}, not of {o.name}", *ask)
    commit, (green, red, unrun) = m.group(2), map(int, m.group(3, 4, 5))
    tip = branch_tip(o.top, branch)
    if tip is None:
        return no(f"branch {one_line(branch)} cannot be read")
    if commit != tip:
        return no(f"the result is of {commit[:12]}, tip is {tip[:12]} ({one_line(branch)}); {LIVE_AGAIN}", *ask)
    ledger = seal_dir(o) / LIVE_LEDGER
    try:  # a reseal does not lift it: fewer scenarios are recorded only at the new commit LIVE_WAY_OUT asks for
        held = [r["green"] + r["red"] + r["unrun"] for _, r in live_results(o)[0] if r["commit"] == commit]
        if held and green + red + unrun < max(held):
            return no(f"sum {green + red + unrun} < {max(held)}, the sum of an earlier result of {commit[:12]}: a "
                      f"result covers every scenario; {LIVE_AGAIN}, or {LIVE_WAY_OUT}")
        digest, now = hashlib.sha256(data).hexdigest(), time.time_ns()
        copy = PurePosixPath(LIVE_COPIES, f"{o.name}-{commit[:12]}-{digest[:12]}.md").as_posix()
        if any(git_quiet(o.top, "check-ignore", "-q", "--", str(p)) != 0 for p in (ledger, seal_dir(o) / copy)):
            return EXIT_CONFIG, [f"live: improve_root must be git-ignored ({shown(o, o.improve)}); nothing recorded"]
        row = {"order": o.name, "area": str(o.area), "branch": branch, "commit": commit, "green": green, "red": red,
               "unrun": unrun, "k": count, "file": str(result), "sha256": digest, "copy": copy, "made_ns": now,
               "made": datetime.fromtimestamp(now / 1e9, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        state = load_sibling("devenv_state")
        old = state.regular_bytes(ledger) if os.path.lexists(ledger) else b""
        # a last line that stopped half way is ended first, with a word that keeps it one line that cannot be read; the
        # ledger is appended to, never put in place anew: the Stop compare watches it as an append file
        line = json.dumps(row, sort_keys=True).encode("ascii") + b"\n"
        line = b" cut\n" + line if old and not old.endswith(b"\n") else line
        (seal_dir(o) / LIVE_COPIES).mkdir(exist_ok=True)
        for place, content, append in ((seal_dir(o) / copy, data, False), (ledger, line, True)):  # the copy first
            if state.regular_write(place, content, append=append) != len(content):
                raise OSError(errno.ENOSPC, "not written whole")
    except OSError as exc:
        return EXIT_CONFIG, [f"live: cannot record in {shown(o, ledger)} ({type(exc).__name__}); record the result "
                             f"again"]
    good, detail = live_check(o, branch, count, tip)
    return 0, [f"live: RECORDED {o.name} {commit[:12]} · green {green} · red {red} · unrun {unrun} (recorded as "
               f"reported; copy {shown(o, seal_dir(o) / copy)})",
               "live: next: dispatch close takes this result" if good else f"live: dispatch close refuses it: {detail}"]


def program_at(tokens) -> int:
    """The place of the program in a row's command: past `uv run` and its options (read as program_problem does)."""
    i = 2 if tokens[:2] == ["uv", "run"] else 0
    while i and i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in UV_VALUE_OPTIONS else 1
    return i


def row_basis(o: Order, row: str, tokens, entry) -> tuple:
    """(basis, None): what the answer of the python run row `row` rests on, so that a later close with the same basis
    may take it; (None, why) for a row no later close may take. Kept is one form only, `uv run ... --directory <the
    tree line's tree> ... python ...`, the tree a linked one, at a commit and clean (files not tracked count), and no
    other word of the command naming a place outside it (OUTSIDE). What the basis cannot tell: a file git ignores, the
    environment, anything outside the tree the program finds by itself."""
    tree, at = tree_of(o), program_at(tokens)
    form = "only `uv run ... --directory <the linked worktree of the tree line> ... python ...` is"
    if not tree or tokens[:at].count("--directory") != 1:
        return None, form
    named = tokens.index("--directory") + 1
    try:
        where = tree_path(o, tree)
        if under_top(o, tokens[named]).resolve() != where:
            return None, form
    except RESOLVE_ERRORS:
        return None, form
    if any(OUTSIDE.search(t) for t in tokens[:named] + tokens[named + 1:]):
        return None, "the command names a place outside the tree"
    top, head = git_path(where, "rev-parse", "--show-toplevel"), git_out(where, "rev-parse", "--verify", "-q", "HEAD")
    if not top or not head:
        return None, f"git cannot read {tree}"
    if Path(top).resolve() == o.top:
        return None, form
    if status_paths(where, submodules=True) != set():
        return None, f"{tree} has changes not committed or files not tracked"
    tools = []
    for call in (tokens[:at + 1] + ["-VV"], ["uv", "--version"], ["git", "--version"]):
        try:
            got = run_command(call, o.top, 60)
        except OSError:
            got = None
        if got is None or got[0] != 0:
            return None, "the version of a tool cannot be read"
        tools.append(got[1].strip())
    return {"order": o.name, "area": str(o.area), "common": str(common_dir(where)), "entry": entry.get("made_ns"),
            "row": row, "tree": str(where), "commit": head.strip(), "tools": tools}, None


def kept_row_ok(rec) -> bool:
    """True when a line of RUN_ROWS holds every key keep_row writes, each of its type."""
    return (isinstance(rec, dict) and isinstance(rec.get("basis"), dict) and type(rec.get("made_ns")) is int
            and all(isinstance(rec.get(k), str) for k in ("detail", "made"))
            and isinstance(rec.get("unstable"), list) and all(isinstance(n, str) for n in rec["unstable"]))


def kept_row(o: Order, basis: dict):
    """The last kept run row with exactly this basis, made in the last KEPT_HOURS; None without one, and when the
    file cannot be read: the row runs then."""
    path, now = seal_dir(o) / RUN_ROWS, time.time_ns()
    try:
        rows = written_records(path, kept_row_ok)[0] if path.is_file() and not path.is_symlink() else []
    except OSError:
        return None
    hits = [r for r in rows if r["basis"] == basis and 0 <= now - r["made_ns"] <= KEPT_HOURS * 3600 * 10**9]
    return hits[-1] if hits else None


def tree_stands(basis: dict) -> bool:
    """True while the tree of `basis` is at its commit and clean, read right before a kept answer is taken: asking
    for the tool versions takes time after row_basis read them. The answer is taken at the moment `git status` reads
    the tree, so it comes last: a later change is like one made after a row that ran read its files. A commit made
    after HEAD is read here is found by the look at HEAD at the end of the close."""
    where = Path(basis["tree"])
    return ((git_out(where, "rev-parse", "--verify", "-q", "HEAD") or "").strip() == basis["commit"]
            and status_paths(where, submodules=True) == set())


def keep_row(o: Order, basis: dict, detail: str, unstable: list) -> str | None:
    """Adds a run row that passed to RUN_ROWS, written as a merge record is (append_line), but without waiting for the
    lock longer than LOCK_WAIT: the answer of the close does not need the record. None, or why not."""
    row = {"basis": basis, "detail": detail, "unstable": unstable, "made_ns": time.time_ns(),
           "made": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        why = append_line(seal_dir(o) / RUN_ROWS,
                          (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8", "replace"),
                          LOCK_WAIT)
    except ImportError:  # no fcntl: append_line's lock is POSIX
        why = "no file lock on this system"
    return f"its record: {why}" if why else None


def close_rows(o: Order, judged: set, timeout: int, no_run, entry=None, used=None, tips=None, live=None, triage=None,
               triaged=None, early=False, seen=None) -> list:
    """[(passed, line)] for the closure rows (X3, X5, X6, X7, X9). With the seal `entry`, a registry row also names how
    many matching rows were added after the seal; `used` collects the verdicts X5 confirmed (verdict_check). A live row
    is judged at the tip X2 read (`tips`, the K2 value), and `live` takes what it confirmed. `triage` (triage_of) sorts
    the H of the second judgment's row, which is CONFIRMED then, and `triaged` takes what the marker keeps of it. With
    `early` (a check before the rows failed, so nothing a row gives can close the order) no run row runs. A python run
    row that a close of this seal entry kept with the same basis (row_basis) does not run again; one that passes now is
    kept. `seen` takes "kept" [C<n> kept now], "loose" {C<n> that passed and is not kept: why} and "unstable" [file
    names the test runner printed, now or when the kept row ran]."""
    out = []
    seen = {} if seen is None else seen
    seen.update(kept=[], loose={}, unstable=[])
    sealed_texts = {}
    if isinstance(entry, dict) and isinstance(entry.get("texts"), dict):
        sealed_texts = {str(Path(k).resolve()): v for k, v in entry["texts"].items()}
    for row in o.rows:
        m = ROW.match(row)
        if not m:
            continue
        n, kind, body, expect = m.group(1), m.group(2), m.group(3).strip(), m.group(4).strip()
        ok, detail, status = False, "", None
        if kind in ("run", "grep0", "files0") and no_run:
            detail = f"not run: {no_run}"
        elif kind == "run" and early:
            detail = "not run: another check failed first; repair it and close again"
        elif kind == "files0":
            hits = sorted(h for pat in re.findall(r"`([^`]+)`", body)
                          for h in glob.glob(str(under_top(o, pat))))
            ok = not hits
            detail = "no file" if ok else (f"{os.path.relpath(hits[0], o.top)} exists"
                                           + (f" (+{len(hits) - 1} more)" if len(hits) > 1 else ""))
        elif kind in ("run", "grep0"):
            tokens = row_command(body)
            module = missing_module(o, tokens) if kind == "run" else None
            at = program_at(tokens) if kind == "run" and tokens and not module and isinstance(entry, dict) else None
            python = at is not None and tokens[at:at + 1] == ["python"]
            basis, why = row_basis(o, row, tokens, entry) if python else (None, None)
            kept = kept_row(o, basis) if basis else None
            if kept and not tree_stands(basis):
                kept, basis, why = None, None, "the tree changed before its kept answer was taken"
            if tokens is None:
                detail = "the command does not split"
            elif module:
                detail = f"test module {module} does not exist"
            elif kept:
                ok, detail = True, (f"{kept['detail']} · passed at {basis['commit'][:12]} on {kept['made']}, "
                                    f"not run again")
                seen["unstable"] += kept["unstable"]
            else:
                try:
                    result = run_command(tokens, o.top, timeout)
                except OSError as exc:
                    result, detail = False, f"cannot run ({type(exc).__name__})"
                if result is None:
                    detail = f"timed out after {timeout} seconds"
                elif result is not False:
                    code, stdout, stderr = result
                    if kind == "grep0":
                        ok = code == 1
                        detail = "no match" if ok else f"expected no match (exit 1), got exit {code}" + (
                            f" · {stdout.splitlines()[0][:80]}" if stdout.strip() else "")
                    else:
                        ok, got = judge_run(expect, code, stdout, stderr)
                        # `grep -c` that counts 0 prints the 0 the row asks for and ends with 1; an error of grep is 2
                        ok = ok or (tokens[0] == "grep" and code == 1 and expect.strip("`") == "0"
                                    and stdout.strip() == "0")
                        detail = got if ok else f"expected {expect}, got {got}"
                    if python:
                        told = {m.group(1): m.group(0) for m in map(UNSTABLE.fullmatch, stdout.splitlines()) if m}
                        detail += "".join(f" · {one_line(ln)[:200]}" for ln in told.values())
                        seen["unstable"] += told
                    if python and ok:
                        after = None
                        if basis:  # read again after the run: what it left, or what moved beside it, is not kept
                            after, why = row_basis(o, row, tokens, entry)
                        if after and after != basis:
                            why = "the tree or a tool changed while it ran"
                        elif after:
                            why = keep_row(o, basis, detail, list(told))
                        if why:
                            seen["loose"][f"C{n}"] = why
                        else:
                            seen["kept"].append(f"C{n}")
        elif kind == "verdict":
            pm = re.match(r"`([^`]+)`", body)
            sort = triage if triage is not None and judge_row(o, body) else None
            ok, detail = verdict_check(o, pm.group(1), used, sort, tips, triaged) if pm else (False, "no path")
            status = "CONFIRMED" if ok and sort is not None else None
        elif kind == "live":  # check_rows refused a row without a branch and a count, or a second one
            (branch, count), *_ = live_rows(o)
            if branch is None or count is None:
                detail = "no branch or no count"
            else:
                tip = branch_tip(o.top, branch) if tips is None else (tips.get(branch) or {}).get("tip")
                ok, detail = live_check(o, branch, count, tip)
                if ok and live is not None:
                    live.update(branch=branch, commit=tip, k=count)
        elif kind == "registry":
            found = re.findall(r"`([^`]+)`", body)
            want = int(expect[:-len(KO_WORDS["rows"])]) if expect[:-len(KO_WORDS["rows"])].isdigit() else -1
            text = read_text_or_none(under_top(o, found[0])) if len(found) >= 2 else None
            if text is None:
                detail = f"cannot read {found[0] if found else 'the registry'}"
            else:
                count = sum(1 for ln in text.splitlines() if ln.startswith(found[1]))
                ok = count == want
                detail = f"expected {want} rows, found {count}"
                if entry is not None:  # the rows the seal did not hold (a file new since the seal held none)
                    before = sealed_texts.get(str(under_top(o, found[0]).resolve())) or ""
                    added = count - sum(1 for ln in before.splitlines() if ln.startswith(found[1]))
                    detail += f" ({added} added after the seal)"
        else:  # judgement row
            ok = f"C{n}" in judged
            detail = "main confirmed (--judged)" if ok else f"not confirmed (pass --judged C{n})"
            paths = [t for t in re.findall(r"`([^`]+)`", body) if re.search(r"-verdict(?:\.r\d+)?\.md$", t)]
            for text in paths:
                good, why = verdict_check(o, text, used)
                if not good:
                    ok, detail = False, why
            status = "CONFIRMED" if ok else None
        out.append((ok, f"C{n} · {kind} · {status or ('PASS' if ok else 'FAIL')} · {detail}"))
    return out


def undo_close(path: Path, home) -> None:
    """Adds `undone` to the closed marker of the order file `path`, found without reading that file: by the place it
    is given at and the place it leads to (a link), each a name and a folder, the folder being the `area` of that
    name's seal, so a copy elsewhere undoes nothing. An abandoned marker and one that cannot be read stay; a marker
    without `first_closed` gets the time first_close reads, which this write moves. Raises Stop when it cannot write."""
    for real in dict.fromkeys((Path(os.path.realpath(path.parent), path.name), Path(os.path.realpath(path)))):
        if not real.name.endswith(ORDER_SUFFIX) or not real.parent.is_dir():
            continue
        found = load_sibling("rules_layer").describe_paths(real.parent, home, main_worktree=True)
        folder = Path(found["toplevel"], found["values"]["improve_root"][0], *SEAL_PARTS)  # seal_dir
        name = real.name[:-len(ORDER_SUFFIX)]
        try:
            ours = Path(read_seal(folder / f"{name}.json")["area"]).samefile(real.parent)
        except (TypeError, KeyError, OSError, ValueError):  # no seal, or one that cannot be read
            ours = False
        marker = folder / f"{name}.closed"
        data = marker_of(marker) if ours else {}
        if not data or data.get("abandoned"):
            continue
        try:
            data.setdefault("first_closed", marker.stat().st_mtime_ns)
            data["undone"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            write_json(marker, data)
        except (OSError, ValueError) as exc:
            raise Stop(f"close: cannot undo the closed marker {marker} ({type(exc).__name__}); nothing was checked")


def why_not_again(o: Order, seal: dict, went, again, sorted_keys, rows: list, seen: dict, other) -> str | None:
    """Why a close whose trees `went` (their paths) moved while its rows ran does not read everything once more by
    itself, or None when it may: it was given no `--sorted` key, `rows` ([(C<n>, passed)]) all passed and its python
    rows are kept, so the second read costs seconds, the tree of the order stood still, and the seal and the order's
    text are still the ones it read. `again`: this was the second read. `other`: it has a failure no move brought."""
    tree = tree_of(o)
    failed = [n for n, ok in rows if not ok]
    if again is not None:
        return "this was the second read"
    if sorted_keys:
        return "--sorted was given, and its keys would confirm what moved unseen"
    if not tree or tree_path(o, tree) in went:
        return "the tree of the order moved"
    if other:
        return "the close fails on another line too"
    if failed:
        return f"{failed[0]} did not pass"
    if seen["loose"]:
        return next(f"{n} is not kept ({why})" for n, why in seen["loose"].items())
    now = read_seal(seal_dir(o) / f"{o.name}.json")
    try:
        same = o.path.read_bytes() == o.raw
    except OSError:
        same = False
    if not same or not isinstance(now, dict) or now["entries"][-1].get("made_ns") != seal["entries"][-1].get("made_ns"):
        return "the order or its seal changed"
    return None


def close(path: Path, home, judged: set, amended: bool, timeout: int, sorted_keys=(), reason=None,
          dry=False, triage=None, again=None) -> tuple:
    """(exit code, lines) of `close`. `sorted_keys` (`--sorted`, with `--reason`) are X2 failures the main session
    sorted: each matching line is shown as CONFIRMED and does not fail; the closed marker keeps them. With `dry`
    (`--dry-run`) no run, grep0 or files0 row runs, the closed marker and the close-fail record are not written, and
    the last line is `close: DRY-RUN PASS|FAIL`. `triage` (`--triage`, triage_of) sorts the H of the second judgment;
    where that is not open (triage_shut), nothing is checked and a closed order stays closed. A close whose trees moved
    while its rows ran calls itself once more when why_not_again finds nothing against it, with `again` ({tree: (the
    HEAD the first read saw, the one it saw at its end)}, the seal's last time, the order's bytes): every check reads
    anew, only engine merges may have moved those trees, on both ways, and the seal and the order are still those."""
    shut = triage_shut(path.parent, home) if triage is not None else None
    if shut:
        return EXIT_FAIL, [f"close: --triage: {shut}; nothing was checked",
                           "close: DRY-RUN FAIL 1 (0 rows not run)" if dry else "close: FAIL 1"]
    if not dry:
        undo_close(path, home)  # first: whatever stops this close, only one that passes makes the order closed again
    failures, o = check_order(path, home, closing=True, amended=amended)
    elsewhere = repository_problem(o, Path.cwd())
    if elsewhere:
        failures.insert(0, f"order: {elsewhere}")
    if o.name is None or o.area is None or not o.area.is_dir():
        return EXIT_FAIL, failures + [f"close: DRY-RUN FAIL {len(failures)} (0 rows not run)" if dry
                                      else f"close: FAIL {len(failures)}"]
    sort, extra, entry, used, confirmed, covered = [], [], None, [], [], {k: 0 for k in sorted_keys}
    info, auto_hits, here, listed = None, {}, None, None  # 2.4 and the marker's new keys (K1 to K4)
    seal = read_seal(seal_dir(o) / f"{o.name}.json")
    no_run, own = None, False
    if not isinstance(seal, dict):
        failures.append(f"close: no seal for {o.name} (dispatched without the order check)" if seal is None
                        else f"close: seal of {o.name} cannot be read; report it to the user")
        no_run = "no seal to confirm the order"
    elif seal.get("area") != str(o.area):  # an order of the same name in another area sealed it
        failures.append(f"close: seal of {o.name} belongs to {seal.get('area')}")
        no_run = "the seal belongs to another order"
    else:
        own = True
        entry, bad = baseline(seal)
        failures += bad
        ret = o.area / f"{o.name}{RETURN_SUFFIX}"
        if ret.is_file() and ret.stat().st_mtime_ns <= entry.get("made_ns", 0):
            failures.append("close: seal is newer than the return: the return file was not written after the latest "
                            "seal entry (a reseal included); reseal before the lane writes its last return, and once "
                            "resealed, have the lane write the return file again")
        fails, sort, changed = area_changes(o, entry, amended)
        failures += fails
        here = common_dir(o.top)  # K1
        records, record_notes = merge_records(o, entry, here)
        unread = []  # U4: the closed markers that cannot be read
        fails, notes, info = tree_changes(o, entry, amended, open_alongside(o, entry, unread), records,
                                          seal["entries"])
        notes = unread + notes
        moved, *read = again or ({}, None, None)
        if again and read != [seal["entries"][-1].get("made_ns"), o.raw]:
            failures.append("close: the order or its seal changed between the two reads of this close; close it again")
        for tree, (old, end) in moved.items():  # a move the rules below may take (another open order names it) too
            where, now, ref = info["k0"].get(tree, (None, None, None))
            why = "HEAD cannot be read" if now is None else "it moved and came back" if now == old else \
                "the tree is on no branch" if ref is None else None
            for a, b in ((old, end), (end, now)):
                if not why and a != b:
                    why = merged_way(where, b, {"on": ref, "head": a}, ref, (), records, {ref: a})[1]
            if why:
                failures.append(f"close: {tree}: HEAD moved during the close ({short(old)} to {short(end)}), and "
                                f"not by engine merges alone ({why}); look at what moved it, then close it again")
        left = []
        for i, (key, line) in enumerate(fails):
            tree_key = key.split(":", 1)[0] if key and ":" in key else None
            by = key if key in sorted_keys else tree_key if tree_key in sorted_keys else None
            if key is not None and by is not None:
                confirmed.append(f"close: CONFIRMED (--sorted): {line[len('close: '):]}")
                covered[by] += 1
            elif key is not None and i in info["auto"]:  # 2.4: after --sorted, by the failure (A5), not its text
                tree, rec, rel, target = info["auto"][i]
                auto_hits.setdefault(tree, []).append((key, line, rec, rel, target))
            else:
                failures.append(line)
                left.append(i)
        back = [f"close: main to sort: auto: a tree of the write list is not confirmed ({why})"  # A6
                for tree, why in info["why"].items() if any(info["owner"].get(i) == tree for i in left)]
        notes += record_notes + list(dict.fromkeys(back))
        texts = entry.get("texts") if isinstance(entry.get("texts"), dict) else {}
        text = next((t for k, t in texts.items() if Path(k) == o.path.resolve() and isinstance(t, str)), None)
        line = write_list_line(text) if text is not None else None
        listed = [[tree, items] for tree, items in fragments_of(line)] if line is not None else None  # K3
        sort += notes + reseal_changes(o, seal["entries"][0], entry) + premise_changes(o, seal["entries"][0], entry)
        if amended:
            sort += amended_lines(o, entry)
        if changed:
            no_run = "the order changed after dispatch"
        extra = [f"close: resealed: {one_line(e['reason'])} (entry {n}, {one_line(e.get('made', '?'))})"
                 for n, e in enumerate(seal["entries"][1:], 2)
                 if isinstance(e.get("reason"), str) and e["reason"].strip()]
    for row in o.rows:
        m = ROW.match(row)
        module = missing_module(o, row_command(m.group(3))) if m and m.group(2) == "run" else None
        if module:
            failures.append(f"close: C{m.group(1)}: test module {module} does not exist")
    failures += return_problems(o)
    if own: failures += question_problems(o, seal, entry)
    if triage is not None and not any(m and m.group(2) == "verdict" and judge_row(o, m.group(3).strip())
                                      for m in map(ROW.match, o.rows)):
        failures.append(f"close: --triage: no verdict row of this order names {o.name}-judge-verdict.md")
    live = {}  # X9: the live result the close confirmed, kept in the marker
    triaged = {}  # X5: where --triage sorted each H, kept in the marker; nothing else here writes to this name
    early = bool(failures) and not no_run and not dry  # a run row may run long, and this close fails already
    other, seen = bool(failures), {}  # `other`: a failure no moved tree brought
    rows = close_rows(o, judged, timeout, no_run or ("dry run" if dry else None), entry, used,
                      info["branches"] if info else None, live, triage, triaged, early, seen)
    auto_lines, by_auto = [], []
    # A1, F4, G6, Q1 to Q3: read again at the end every tree a confirmation leans on (its own lines, or the target of
    # a lane line) and every confirmed lane: all `git status` first, then HEADs and branches, the branch tips last,
    # then nothing but the marker is written. What moved, or cannot be read, keeps its failures.
    lanes = auto_hits.get(None, [])
    needed = [t for t in auto_hits if t is not None] + [h[4] for h in lanes if h[4] not in auto_hits]
    needed = list(dict.fromkeys(needed))
    k0 = info["k0"] if info else {}
    dirty = {t: status_paths(k0[t][0]) for t in needed}
    clean = {h[3]: status_paths(Path(h[3]), submodules=True) == set() for h in lanes}
    ends = {t: git_out(where, "rev-parse", "--verify", "-q", "HEAD") for t, (where, _, _) in k0.items()}
    ends = {t: end.strip() if end and FULL_ID.fullmatch(end.strip()) else None for t, end in ends.items()}
    heads = {t: (ends[t], branch_of(k0[t][0])) for t in needed}
    at = {h[3]: (git_out(Path(h[3]), "rev-parse", "--verify", "-q", "HEAD"), same_checkout(Path(h[3]), here))
          for h in lanes}
    tips = {t: branch_tip(k0[t][0], k0[t][2]) if k0[t][2] else None for t in needed}
    still = {t: dirty[t] is not None and heads[t][0] is not None and heads[t][0] == k0[t][1]
             and heads[t][1] == k0[t][2] and tips[t] is not None and tips[t] == k0[t][1]
             for t in needed}
    for tree, (_, now, _) in k0.items():  # U2: what git log read at the HEAD K0 read misses a later commit
        if ends[tree] != now:  # a repository without commits reads None at both ends
            look, same = ("look at what moved it, then ", " with the same command") if sorted_keys else ("", "")
            failures.append(f"close: {tree}: HEAD moved during the close ({short(now)} to "
                            f"{ends[tree][:12] if ends[tree] else 'a HEAD that cannot be read'}); {look}close it "
                            f"again{same}")

    def confirm(key, line, rec):
        auto_lines.append(f"close: CONFIRMED (auto: engine merge {rec['merge'][:12]} of {one_line(rec['order'])})"
                          f": {line[len('close: '):]}")
        by_auto.append({"key": key, "line": line, "merge": rec["merge"]})  # K4
    for tree, hits in auto_hits.items():
        if tree is None:  # G1: a new worktree of a merged order: clean, at the merged tip, its target still in place
            for key, line, rec, lane, target in hits:
                head, own_checkout = at[lane]
                stands = clean[lane] and head and head.strip() == rec["tip"] and own_checkout
                if stands and still.get(target):
                    confirm(key, line, rec)
                else:
                    failures.append(line)
                    other = other or not stands  # else its target moved, which a second read may take
            continue
        if not still[tree]:
            failures += [line for _, line, _, _, _ in hits]
            sort.append("close: main to sort: auto: a tree of the write list moved during the close; its lines are "
                        "not confirmed")
            continue
        kept = [hit for hit in hits if hit[3] is None or hit[3] not in dirty[tree]]
        if len(kept) < len(hits):  # a path git status names now: that path line fails
            failures += [line for _, line, _, rel, _ in hits if rel is not None and rel in dirty[tree]]
            sort.append("close: main to sort: auto: a path of the write list changed during the close; its line is "
                        "not confirmed")
        for key, line, rec, _, _ in kept:
            confirm(key, line, rec)
    if live:  # read again before the marker: the rows may run long, and the branch or the last result may have moved
        now = branch_tip(o.top, live["branch"])
        good, why = live_check(o, live["branch"], live["k"], now)
        if now != live["commit"]:
            failures.append(f"close: live: branch {one_line(live['branch'])} moved during the close "
                            f"({live['commit'][:12]} to {now[:12] if now else 'none'}); close it again")
        elif not good:
            failures.append(f"close: live: the result recorded during the close is not green: {why}")
        other = other or now != live["commit"] or not good
    went = {t: (now, ends[t]) for t, (_, now, _) in k0.items() if ends[t] != now}
    if went and not dry:
        names = [f"C{m.group(1)}" for m in map(ROW.match, o.rows) if m]
        why = why_not_again(o, seal, [k0[t][0] for t in went], again, sorted_keys,
                            list(zip(names, (ok for ok, _ in rows))), seen, other or any(not ends[t] for t in went))
        if why is None:
            code, lines = close(path, home, judged, amended, timeout, sorted_keys, reason, dry, triage,
                                (went, seal["entries"][-1].get("made_ns"), o.raw))
            return code, [f"close: main to sort: {t} moved during the close ({short(old)} to {short(end)}); "
                          f"everything was read again" for t, (old, end) in went.items()] + lines
        sort.append(f"close: main to sort: not read again: {why}")
    unstable = list(dict.fromkeys(seen["unstable"]))
    sort += [f"close: main to sort: unstable: {one_line(name)}" for name in unstable]
    sort += [f"close: main to sort: {n} is not kept for the next close ({one_line(why)})"
             for n, why in seen["loose"].items()]
    if seen["kept"]:
        extra.append(f"close: kept: {', '.join(seen['kept'])}: for {KEPT_HOURS} hours a close of this seal entry at "
                     f"the same commit takes the answer and does not run the row again")
    kinds = [m.group(2) for m in map(ROW.match, o.rows) if m]  # one per row; a run row `early` left out is no failure
    failed = len(failures) + sum(1 for (ok, _), kind in zip(rows, kinds) if not ok and not (early and kind == "run"))
    if used:
        extra.append("close: verdicts used: " + ", ".join(f"{p} (round {n}, sha256 {d[:12]})" for p, n, d in used))
    keys = [f"close: sorted key {one_line(k)}: {n} lines" for k, n in covered.items()] if sorted_keys else []
    lines = failures + sort + confirmed + auto_lines + keys + [line for _, line in rows] + extra
    if dry:  # a row it did not run is no failure: f counts the failure lines and the other rows that failed
        skipped = [ok for (ok, _), kind in zip(rows, kinds) if kind in ("run", "grep0", "files0")]
        f = failed - len(skipped) + sum(skipped)
        return (EXIT_FAIL if f else 0), lines + [f"close: DRY-RUN {'FAIL ' + str(f) if f else 'PASS'} "
                                                f"({len(skipped)} rows not run)"]
    if failed:
        if own:  # a close that ran and failed: this order no longer masks another one's failures (masks)
            lines += record_close_fail(o, failed)
        return EXIT_FAIL, lines + [f"close: FAIL {failed}"]
    marker = seal_dir(o) / f"{o.name}.closed"
    first = time.time_ns()  # T2: the first close's time, kept when the order is closed again
    if marker.exists():
        first = first_close(marker)[1]
        if first is None:  # U4: a time no seal entry is made before, so it masks nothing, rather than the file's time
            first = 0
            lines.append(f"close: main to sort: the closed marker of {o.name} cannot be read; its first close time is "
                         f"unknown, so it masks no other order's lines")
    basis = basis_now(info["branches"]) if info else {}  # U1: read after the rows, right before the marker
    try:
        write_json(marker, {"order": o.name, "closed": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "judged": sorted(judged), "sorted": sorted(sorted_keys), "reason": reason,
                            "confirmed": confirmed, "auto": by_auto, "common": str(here) if here else None,
                            "branches": basis, "list": listed, "first_closed": first,
                            **({"live": live} if live else {}), **({"triage": triaged} if triaged else {}),
                            **({"unstable": unstable} if unstable else {})})
    except OSError as exc:
        raise Stop(f"close: cannot write closed marker {marker} ({type(exc).__name__})")
    lines.append(f"close: next: write the registry row: {ENTRY} records add {shlex.quote(str(o.top))} "
                 f"{o.area.name} {o.name} Completed '<summary>'")
    return 0, lines + ["close: PASS"]


def amended_lines(o: Order, entry: dict) -> list:
    """`close: main to sort: amended: ...` lines with `--order-amended`: every line appended to the sealed order text
    and every widened item the closing check reads (widened)."""
    texts = entry.get("texts") if isinstance(entry.get("texts"), dict) else {}
    old = next((t for k, t in texts.items() if Path(k) == o.path.resolve() and isinstance(t, str)), None)
    new = read_text_or_none(o.path)
    out = []
    if old is not None and new is not None and new.startswith(old):
        out += [f"close: main to sort: amended: {one_line(ln.rstrip())}" for ln in new[len(old):].splitlines()
                if ln.strip()]
    for tree, items in widened(o):
        out += [f"close: main to sort: amended: widened: {one_line(tree)}: {one_line(item)}" for item in items]
    return out


def record_close_fail(o: Order, failed: int) -> list:
    """Appends one line `<ns> <time> failed <n>` to `<name>.close-fail` beside the seal: a file of its own (the
    seal's entries are the baseline, and the Stop compare reads a changed seal header as a rewrite), only ever
    appended, so the Stop compare watches it as an append file. [] or one line when it cannot."""
    path = seal_dir(o) / f"{o.name}{CLOSE_FAIL}"
    now = time.time_ns()
    line = f"{now} {datetime.fromtimestamp(now / 1e9, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} failed {failed}\n"
    try:
        if path.is_symlink():
            raise OSError("a link")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError as exc:
        return [f"close: cannot record the failed close in {shown(o, path)} ({type(exc).__name__}); this order still "
                f"masks other orders"]
    return []


def abandon(path: Path, home, reason: str) -> tuple:
    """(exit code, lines) of `close --abandon`: the closed marker of a sealed order the main session gives up, marked
    abandoned with the reason, so it no longer masks other orders and its registry row is Superseded."""
    _, o = check_order(path, home, closing=True)
    elsewhere = repository_problem(o, Path.cwd())
    if elsewhere:
        return EXIT_FAIL, [f"order: {elsewhere}", "close: FAIL 1"]
    if o.name is None or o.area is None or not o.area.is_dir():
        return EXIT_FAIL, ["close: the order names no area folder; nothing to abandon", "close: FAIL 1"]
    seal = read_seal(seal_dir(o) / f"{o.name}.json")
    marker = seal_dir(o) / f"{o.name}.closed"
    why = (f"no seal for {o.name} (nothing to abandon)" if seal is None else
           f"seal of {o.name} cannot be read; report it to the user" if seal == "broken" else
           f"seal of {o.name} belongs to {seal.get('area')}" if seal.get("area") != str(o.area) else
           f"{o.name} is closed already" if marker.exists() else None)
    if why:
        return EXIT_FAIL, [f"close: {why}", "close: FAIL 1"]
    try:
        write_json(marker, {"order": o.name, "closed": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "abandoned": True, "reason": reason, "judged": [], "sorted": []})
    except OSError as exc:
        raise Stop(f"close: cannot write closed marker {marker} ({type(exc).__name__})")
    return 0, [f"close: ABANDONED {o.name}: {one_line(reason)}",
               f"close: next: write the registry row: {ENTRY} records add {shlex.quote(str(o.top))} {o.area.name} "
               f"{o.name} Superseded '<summary>'"]


# --- merge (M1 to M6) -----------------------------------------------------------------------------------
def unfinished(top: Path):
    """[the IN_PROGRESS git paths there are in the tree], or None when git cannot tell (M3, G9)."""
    found = []
    for part in IN_PROGRESS:
        place = git_path(top, "rev-parse", "--git-path", part)
        if place is None:
            return None
        if os.path.lexists(top / place):
            found.append(part)
    return found


def left_state(state) -> str:
    """The words `merge` adds for what unfinished() found: '' for nothing, else '; ...' (G9)."""
    if state == []:
        return ""
    if state is None:
        return "; the merge state of the tree cannot be read"
    if "MERGE_HEAD" in state:
        return "; an unfinished merge is left (git merge --abort)"
    return "; an unfinished rebase, cherry-pick or revert is left"


def ignore_files_on_the_way(o: Order, top: Path, record: Path, rels) -> list:
    """G10: the `.gitignore` paths a merge into the main worktree changes in the record's folder or a folder above
    it; whether git ignores the record after such a merge cannot be read before it is made."""
    if top != o.top:
        return []
    try:
        rel = PurePosixPath(record.relative_to(o.top).as_posix())
    except ValueError:
        return []
    return [r for r in rels if PurePosixPath(r).name == ".gitignore"
            and (PurePosixPath(r).parent == PurePosixPath(".") or rel.is_relative_to(PurePosixPath(r).parent))]


def write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def append_line(path: Path, data: bytes, wait=None):
    """M6 (G2): puts `path` in place again with the record line `data` (ending with a line feed) and its done line
    (done_line; F5) added. Under an exclusive lock on the seal folder: the file now (a regular file, never through a
    link; none yet reads as empty) with an incomplete last piece set aside on a line of its own as `{"incomplete":
    ...}` (Q6: never made whole, so never a record or a done line, and counted as a line not read), the record line
    and the done line are
    written to a temporary file in the same folder, synced and read back, and only then put in place with
    os.replace, so a reader sees the old file or the whole new one, never a line whose write can still fail. The
    folder is synced after the replace; a failure there is not reported, the new file being whole and in place.
    `wait`: the seconds to try for the lock; None waits as long as another process holds it.
    None, or why not (nothing is put in place then)."""
    import fcntl  # the engine's locks are POSIX (review_rounds.locked_ledger)
    try:
        lock = os.open(path.parent, os.O_RDONLY)
    except OSError as exc:
        return type(exc).__name__
    tmp, end = None, time.monotonic() + (wait or 0)
    try:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX if wait is None else fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(max(0, min(0.1, end - time.monotonic())))
                if time.monotonic() >= end:  # read after the sleep: no try past the limit
                    return "another process holds the lock"
        if path.is_symlink() or (path.exists() and not path.is_file()):
            return "not a regular file"
        old = path.read_bytes() if path.exists() else b""
        if old and not old.endswith(b"\n"):  # Q6: an incomplete last piece never becomes a line that reads
            head, cut, piece = old.rpartition(b"\n")
            old = head + cut + json.dumps({"incomplete": piece.decode("utf-8", "replace")}).encode("ascii") + b"\n"
        new = old + data + done_line(data[:-1]) + b"\n"
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
        try:
            write_all(fd, new)
            os.fsync(fd)
            if os.pread(fd, len(new) + 1, 0) != new:
                return "the file read back is not the file written"
        finally:
            os.close(fd)
        os.replace(tmp, path)
        tmp = None
        try:
            os.fsync(lock)
        except OSError:
            pass  # the new file is whole and in place; the folder entry reaches the disk with the next sync
        return None
    except OSError as exc:
        return type(exc).__name__
    finally:
        if tmp is not None and os.path.lexists(tmp):
            os.unlink(tmp)
        os.close(lock)


def merge_order(path: Path, home, dry: bool) -> tuple:
    """(exit code, lines) of `merge` (M1 to M6): the one branch of a closed order merged into the branch of the
    current tree by a merge commit the engine makes (never a fast-forward of the merged branch itself), as the closed
    marker recorded it, and the merge record appended to `merges.jsonl`
    beside the seals. Any check that fails is one `merge: <reason>` line and exit 6, before anything is merged."""
    o = Order(path, home)
    check_header(o, [])

    def no(why):
        return EXIT_FAIL, [f"merge: {why}"]
    if o.name is None or o.area is None or not o.area.is_dir():
        return no("the order names no area folder")
    if o.path.resolve().parent != o.area.resolve():  # U6: a copy elsewhere is not the order the seal and marker name
        return no(f"the order file given is not {o.name}{ORDER_SUFFIX} in its area folder {shown(o, o.area)}; "
                  f"give that file")
    elsewhere = repository_problem(o, Path.cwd())
    if elsewhere:
        return no(elsewhere)
    folder, name = seal_dir(o), o.name
    seal = read_seal(folder / f"{name}.json")
    if not isinstance(seal, dict):
        return no(f"no seal for {name}" if seal is None else f"seal of {name} cannot be read; report it to the user")
    if seal.get("area") != str(o.area):
        return no(f"seal of {name} belongs to {one_line(seal.get('area'))}")
    marker = folder / f"{name}.closed"  # M1
    if not marker.exists():
        return no(f"{name} is not closed (no closed marker); close it first")
    data = marker_of(marker)
    if data.get("order") != name:  # T5: a marker that names another order (or none) is no basis to merge on
        return no(f"the closed marker of {name} names another order, or none")
    if data.get("abandoned"):
        return no(f"{name} was abandoned")
    if "undone" in data:
        return no(f"the last closing check of {name} did not pass after its closed marker was written; fix what it "
                  f"named and close it again")
    basis = data.get("branches")
    if not isinstance(data.get("common"), str) or not isinstance(basis, dict):
        return no(f"the closed marker of {name} records no merge basis (closed before dispatch merge); close it "
                  f"again, or merge it by hand")
    here = common_dir(Path.cwd())
    if here is None or data["common"] != str(here):
        return no(f"the closed marker of {name} is of another repository")
    if len(basis) != 1:
        return no(f"the closed marker of {name} records {len(basis)} branches; dispatch merge takes one (merge by "
                  f"hand)")
    (branch, item), = basis.items()
    item, shown_b = item if isinstance(item, dict) else {}, one_line(branch)
    tip, allowed = item.get("tip"), item.get("paths")
    if (not isinstance(tip, str) or not FULL_ID.fullmatch(tip)) and item.get("uncommitted"):  # T1, U1
        return no(f"the tree of {shown_b} had changes not committed when {name} closed (or its git status could not "
                  f"be read); commit them and close it again")
    if (not isinstance(tip, str) or not FULL_ID.fullmatch(tip)) and item.get("untracked"):  # U1
        return no(f"the tree of {shown_b} had files git does not track when {name} closed (or they could not be "
                  f"listed); add and commit them, or ignore them, and close it again")
    if not isinstance(tip, str) or not FULL_ID.fullmatch(tip):
        return no(f"the closed marker of {name} records no tip of {shown_b} (the branch was gone, moved during the "
                  f"close or unread)")
    if not isinstance(item.get("tree"), str) or not item["tree"]:
        return no(f"the closed marker of {name} records no tree of the write list on {shown_b}")
    if not isinstance(allowed, list) or not all(isinstance(p, str) for p in allowed):
        return no(f"the closed marker of {name} records no paths of {shown_b}")
    live, rows, least = data.get("live"), live_rows(o), None
    if live is not None or rows:  # X9: the live result is one of the tip to merge, and still the last one
        if not isinstance(live, dict) or type(live.get("k")) is not int:
            return no(f"the closed marker of {name} records no live result; close it again")
        if live.get("commit") != tip:
            return no(f"the closed marker of {name} records the live result of {one_line(str(live.get('commit'))[:12])}"
                      f", not of the tip {tip[:12]}; record one of the tip and close it again")
        if len(rows) != 1 or rows[0][0] != branch or rows[0][1] is None:
            return no(f"the live row of {name} is not the one it was closed with; close it again")
        least = max(live["k"], rows[0][1])  # the row now: a reseal after the close may ask for more
        good, why = live_check(o, branch, least, tip)
        if not good:
            return no(f"the live result of {shown_b} is not green now: {why}")
    top = git_path(Path.cwd(), "rev-parse", "--show-toplevel")
    if not top:
        return no("the current folder is in no git tree, or its path is not UTF-8")
    top = Path(top).resolve()  # the path whole: bytes, only git's line feed comes off (F6, G5)
    if branch_tip(top, branch) != tip:  # M2, by the exact ref (Q5)
        return no(f"branch {shown_b} is not at the tip its close checked ({tip[:12]})")
    into = branch_of(top)  # M3
    if into is None:
        return no("the current tree is not on a branch")
    if into == branch:
        return no(f"the current tree is on {shown_b}, the branch to merge")
    state = unfinished(top)
    if state is None:
        return no("the current tree cannot be checked (git rev-parse failed)")
    if state:
        return no("a merge, rebase, cherry-pick or revert is in progress in the current tree")
    dirty = git_bytes(top, "status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignore-submodules=none")
    if dirty is None:
        return no("the current tree cannot be checked (git status failed)")
    if dirty:
        return no("the current tree has changes not committed")
    base = git_out(top, "rev-parse", "--verify", "-q", "HEAD")
    base = base.strip() if base else ""
    if not FULL_ID.fullmatch(base):
        return no("the current tree has no commit to merge into")
    made = git_out(top, "merge-tree", "--write-tree", "--no-messages", base, tip)  # M4: exit 0 only, no conflict
    made = made.split()[0] if made and made.split() else ""
    if not FULL_ID.fullmatch(made):
        return no(f"{shown_b} does not merge without a conflict into {one_line(into)} (git merge-tree)")
    delta = git_bytes(top, "diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=none", base, made)
    if delta is None:
        return no("the merge cannot be read (git diff failed)")
    names = [x for x in delta.split(b"\0") if x]
    if not names:
        return no("the merge changes no path")
    try:
        rels = [x.decode("utf-8") for x in names]
    except UnicodeDecodeError:
        return no("the merge changes a path that is not UTF-8")
    if any(REPLACEMENT in r or any(unicodedata.category(c) in LINE_BREAKERS for c in r) for r in rels):
        return no("the merge changes a path with a control character or U+FFFD")
    outside = [r for r in rels if not allowed_in(r, allowed)]
    if outside:
        return no(f"the merge changes {len(outside)} paths outside the write list of {name}: {one_line(outside[0])}")
    # U7: a path above one the merge makes that is a file or a link here stands in its way too
    ups = sorted({p.as_posix() for r in rels for p in PurePosixPath(r).parents if p != PurePosixPath(".")} - set(rels))
    ups = [u for u in ups if os.path.islink(top / u) or (os.path.lexists(top / u) and not os.path.isdir(top / u))]
    # G9: nothing of the user's lost
    tracked = git_bytes(top, "--literal-pathspecs", "ls-files", "-z", "--", *rels, *ups)
    if tracked is None:
        return no("the current tree cannot be checked (git ls-files failed)")
    known = {x.decode("utf-8", "replace") for x in tracked.split(b"\0") if x}
    blocked = [r for r in ups + rels if r not in known and os.path.lexists(top / r)]
    if blocked:
        return no(f"the merge would overwrite {len(blocked)} paths git does not track here: {one_line(blocked[0])}")
    record = folder / MERGES
    if git_quiet(o.top, "check-ignore", "-q", "--", str(record)) != 0:  # the record holds absolute paths
        return EXIT_CONFIG, [f"merge: improve_root must be git-ignored ({shown(o, o.improve)}); nothing merged"]
    rules = ignore_files_on_the_way(o, top, record, rels)  # G10
    if rules:
        return no(f"the merge changes {one_line(rules[0])} on the way to the merge records, so whether git ignores "
                  f"them after it cannot be read before; merge it by hand")
    if dry:
        return 0, [f"merge: DRY-RUN PASS {name} ({len(rels)} paths)"]
    # M5 (F1): the engine makes the merge commit of the previewed tree itself, so the commit it records is always
    # one it made; G3: the branch moves to it only from `base` (git's compare and swap), then the tree follows
    message = f"Merge branch '{branch}' into {into}"
    new = git_path(top, "commit-tree", made, "-p", base, "-p", tip, "-m", message) or ""
    if not FULL_ID.fullmatch(new):
        return no("git commit-tree failed; nothing was merged")
    unreachable = f"the merge commit {new[:12]} the engine made is left unreachable"
    state = unfinished(top)
    if branch_of(top) != into or git_path(top, "rev-parse", "--verify", "-q", "HEAD") != base or state != []:
        return no(f"the current tree changed since the preview; nothing was merged ({unreachable})"
                  f"{left_state(state)}")
    # Q7: the index is refreshed before the branch moves, and no git call after the move has its result left unread
    if git_quiet(top, "update-index", "-q", "--refresh") != 0:
        return no(f"the index of the current tree cannot be refreshed; nothing was merged ({unreachable})")
    good, why = live_check(o, branch, least, tip) if least is not None else (True, "")  # X9: once more before the move
    if not good:
        return no(f"the live result of {shown_b} is not green now: {why}; nothing was merged ({unreachable})")
    ref, shown_i = f"refs/heads/{into}", one_line(into)
    unknown = f"cannot be known: {one_line(ref)} cannot be read again; sort it by hand (git status, git log)"

    def elsewhere(on):  # U5 (V M2): the tree went to another branch after the last check; read-tree followed it there
        return "" if on == into else (f"; the current tree is on {one_line(on) if on else 'no branch'} now, not on "
                                      f"{shown_i}, and its index and working tree hold the merge's changes (see git "
                                      f"status)")
    if git_bytes(top, "update-ref", "-m", message, ref, new, base) is None:
        moved = branch_tip(top, into)  # T4: git may have moved it before it failed or timed out; read the exact ref
        if moved is None:  # U5
            return no(f"git update-ref failed, and whether it moved branch {shown_i} to the merge commit {new[:12]} "
                      f"{unknown}")
        if moved == new:  # U3: this merge, or another merge of the order in the same second that made the same commit
            try:
                done = any(r["merge"] == new and r["order"] == name and r["into"] == into and r["tree"] == str(top)
                           for r in written_records(record)[0]) if record.exists() else False
            except OSError:
                done = False
            if done:  # the other merge made it, followed it and recorded it: nothing of it is touched
                return 0, [f"merge: {name} is already merged and recorded ({new[:12]}); nothing was done here"]
            return no(f"branch {shown_i} is at the merge commit {new[:12]}, but git update-ref failed here: another "
                      f"merge of {name} may have made the same commit, so the branch is not set back; no record is "
                      f"written, and the index and working tree may not follow it yet; sort it by hand (git status)")
        return no(f"branch {shown_i} is no longer at {base[:12]} (it is at {moved[:12]}); nothing was merged "
                  f"({unreachable})" if moved != base else
                  f"git update-ref failed and branch {shown_i} is still at {base[:12]}; nothing was merged "
                  f"({unreachable})")
    if git_bytes(top, "read-tree", "-m", "-u", base, new) is None:
        back = git_bytes(top, "update-ref", "-m", "dispatch merge: set back", ref, base, new)
        now = branch_tip(top, into) if back is None else base  # U5: a set back that failed may still have moved it
        away = elsewhere(branch_of(top))
        if now is None:
            return no(f"the working tree could not follow the merge commit {new[:12]}{away}, and whether branch "
                      f"{shown_i} was set back to {base[:12]} {unknown}")
        return no(f"the working tree could not follow the merge, so the branch is set back to {base[:12]}; the "
                  f"index and the working tree may be left half changed (see git status){away}; nothing was merged "
                  f"({unreachable})" if now == base else
                  f"the working tree could not follow the merge commit {new[:12]} and the branch could not be set "
                  f"back to {base[:12]}; the index and the working tree may be left half changed{away}; sort it by "
                  f"hand")
    on, now, state = branch_of(top), branch_tip(top, into), unfinished(top)
    if on != into:  # U5 (V M2): both branches and what the index holds
        return EXIT_FAIL, [f"merge: merge commit {new[:12]} is left without a record (the current tree left the "
                           f"branch): branch {shown_i} moved to it{elsewhere(on)}; undo it or sort it by hand"]
    why = ("the branch is not at it" if now != new else
           left_state(state)[2:] or None)  # G9: the state read, and nothing unfinished in it
    if why:
        return EXIT_FAIL, [f"merge: merge commit {new[:12]} is left without a record ({why}); undo it or sort it by "
                           f"hand"]
    if git_quiet(o.top, "check-ignore", "-q", "--", str(record)) != 0:  # G10: read again before the record
        return EXIT_CONFIG, [f"merge: git no longer ignores the merge records after the merge; merge commit "
                             f"{new[:12]} is left without a record"]
    row = {"order": name, "area": str(o.area), "branch": branch, "tip": tip, "base": base, "merge": new,
           "into": into, "tree": str(top), "common": str(here), "paths": rels, "made_ns": time.time_ns()}  # M6
    why = append_line(record, (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
    if why:
        return EXIT_CONFIG, [f"merge: cannot write the merge record {shown(o, record)} ({why}); merge commit "
                             f"{new[:12]} is left without a record"]
    return 0, [f"merge: PASS {name} {new[:12]}",
               "merge: next: the close of an order sealed before this merge confirms its branch and path lines on "
               "its own (close: CONFIRMED (auto: engine merge ...))"]


# --- plan (gradeplan U2): the proposed grade, the procedure of that grade and the order template -----------------
# The steps of each grade: (role word, a confirming round follows). The code names no lane type: the second-judgment
# step gets the lane rules_layer.second_judgment reads and the other roles the lanes rules_layer.lanes reads from the
# baseline's default table and the project layer, both at run time (`lanes:` lines; the role line of the template).
PLAN_STEPS = {"①": (("implement", False),),
              "②": (("implement", False), ("review", True)),
              "③": (("plan", False), ("goal-review", False), ("implement", False), ("review", True)),
              "④": (("design main", False), ("goal-review", True), ("implement", False), ("review", True),
                    ("second-judgment", True))}
PLAN_NAME = re.compile(r"[A-Za-z0-9._-]+")  # ASCII only; no `/`, no `..`, no leading `.` (plan_name_problem)
PLAN_TEST = re.compile(r"test_[A-Za-z0-9_]*\.py")  # a test file `--only` takes: tests/<name>, a word without quoting
PLAN_TREE_BAD = re.compile(r"[\s`'\"\\]")  # a tree the order's tree line and a closure command take whole
LANE_NAME = re.compile(r"[A-Za-z0-9_.:-]+")
ROLE_HOLDER = "<<role-id>> · <<role-model>> · <<role-effort>>"
# A run row O7 takes as it is (an allowed program, the tree named), so a template fails only on its placeholder.
TEST_HOLDER = "`uv run --no-project --directory {tree} python <<test-command>>`"
# The sample value of each placeholder for the self check: each one a value its line takes.
SAMPLES = {"<<title>>": "sample", "<<goal>>": "sample", "<<clause>>": "1", "<<role-id>>": "sample-lane",
           "<<role-model>>": "sample-model", "<<role-effort>>": "sample-effort", "<<branch>>": "sample-branch",
           "<<context>>": "sample", "<<decisions>>": "sample", "<<test-command>>": "sample.py",
           "<<live-scenarios>>": "1"}


def plan_name_problem(name: str) -> str | None:
    """Why `name` cannot name an order `plan` writes, or None: the characters, and what O1 refuses in a name."""
    if not PLAN_NAME.fullmatch(name) or ".." in name or name.startswith("."):
        return (f"order name {one_line(name)!r} takes ASCII letters, digits, '.', '_' and '-' only, with no '..' and "
                f"no leading '.'")
    if name.endswith(RESERVED_ENDINGS):
        return (f"order name {name} ends with one of {', '.join(RESERVED_ENDINGS)} (reserved for verdicts and main "
                f"notes)")
    if name.startswith(MAIN_NOTE_PREFIX):
        return (f"order name {name} starts with {MAIN_NOTE_PREFIX} (reserved for main notes "
                f"{MAIN_NOTE_PREFIX}<order>.md)")
    return None


def plan_second(top: Path, home):
    """The second-judgment lane rules_layer.second_judgment names, or None when it cannot be read."""
    try:
        rl = load_sibling("rules_layer")
        lane = rl.second_judgment(rl.user_file(home)[0], rl.project_file(top)[0])[0]
    except Exception:
        return None
    return lane if isinstance(lane, str) and LANE_NAME.fullmatch(lane) else None


def plan_lanes(top: Path, home, grade: str) -> tuple:
    """(the role line value of the grade's implementation lane or None, the `lanes:` lines): the rows of
    rules_layer.lanes, or the one reason it cannot give them, after its warnings. None keeps the placeholder."""
    try:
        rl = load_sibling("rules_layer")
        rows, warns, problem = rl.lanes(top, home, str(GRADES.index(grade) + 1))
        out = [f"lanes: {one_line(w)}" for w in warns]
        if problem is not None:
            return None, out + [f"lanes: {one_line(problem)}"]
        role = next(r for r in rows if r[0].split("@")[0] == "implement")
        return f"{role[1]} · {role[2]} · {role[3]}", out + [f"lanes: {rl.lane_row(r)}" for r in rows]
    except Exception as exc:  # the plan still writes its template; the placeholder stays and O15 refuses it
        return None, [f"lanes: the lanes cannot be read ({type(exc).__name__})"]


def plan_tests(where: Path, paths) -> list:
    """The test files the C1 row runs (`--only`): a given path `tests/<test_*.py>` of the tree, and for a code path
    `<dir>/<name>.py` the file `tests/test_<name>.py` when the tree holds it (one that cannot be stat'ed is named too,
    as plan_more does). No other file of the tests folder."""
    out = []
    for text in paths:
        try:
            p = Path(text).expanduser()
            rel = PurePosixPath(p.resolve().relative_to(where).as_posix() if p.is_absolute() else text)
        except (*RESOLVE_ERRORS, ValueError):
            continue
        parts = rel.parts
        if len(parts) == 2 and parts[0] == "tests" and PLAN_TEST.fullmatch(parts[1]):
            name = parts[1]
        elif rel.suffix == ".py" and not path_class(rel.as_posix(), False)["test"] \
                and not TEST_NAME.fullmatch(rel.name):
            name = f"test_{rel.stem}.py"
            if not PLAN_TEST.fullmatch(name):
                continue
            try:
                if not stat.S_ISREG((where / "tests" / name).stat().st_mode):
                    continue
            except OSError as exc:
                if exc.errno in NOT_THERE:
                    continue  # a companion that cannot be stat'ed otherwise is named: leaving it out is the risk
        else:
            continue
        if name not in out:
            out.append(name)
    return out


# plantests: the tests that read the whole scripts folder (one names a script only in pieces, as "co" + "dex_quota.py")
PLAN_SCRIPTS_TESTS = ("test_crossplatform.py", "test_docs.py", "test_baseline.py")
# The close `--timeout` a C1 of every test file needs: full runs of this repository's 102 to 104 files took 40 to 54
# minutes (2026-12-28, 2 jobs), past DEFAULT_TIMEOUT. A fixed value, not one measured per tree: raise it when a full
# run comes near 90 minutes.
PLAN_WHOLE_TIMEOUT = 5400
NOT_THERE = (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP)  # no file here: pathlib's is_file says False too


def plan_more(where: Path, paths, files: list) -> tuple:
    """(the C1 files, the `plan: C1` line or None): `files` (plan_tests's, in their order), then by name each
    `tests/test_*.py` of the tree whose text names a write-list path that is no test file (a test file: a `.py` under
    a TEST_DIRS folder whose name TEST_NAME takes; `scripts/test_runner.py`, a fixture or a helper is a source) by its
    file name, and the stem of a `.py`, as a whole word (a file that cannot be stat'ed or read joins too), the tests of
    PLAN_SCRIPTS_TESTS the tree holds when a code path lies under a `scripts` folder, and `test_docs.py` for a `.md`
    path. With no such path no test file is read. When files are added and they all come to more than half of the
    tree's test files (each `tests/test_*.py` of the write list not made yet counted as held, a name PLAN_TEST
    refuses too), or a file joins whose name PLAN_TEST refuses, the files are None: C1 runs every test file."""
    sources, fixed, planned = {}, set(), set()  # sources: a path's file name to the words that name it
    for text in paths:
        try:
            p = Path(text).expanduser()
            rel = PurePosixPath(p.resolve().relative_to(where).as_posix() if p.is_absolute() else text)
        except (*RESOLVE_ERRORS, ValueError):
            continue
        parts, folder = rel.parts, text.endswith("/")
        if not folder and len(parts) == 2 and parts[0] == "tests" and fnmatch.fnmatchcase(parts[1], "test_*.py"):
            planned.add(parts[1])  # a test file of the half, whatever PLAN_TEST says of its name
        if not folder and rel.suffix == ".py" and path_class(rel.as_posix(), False)["test"] \
                and TEST_NAME.fullmatch(rel.name):
            continue  # a test file; PLAN_TEST only says which names `--only` takes
        if not rel.name:
            continue
        stem = [rel.stem] if not folder and rel.suffix == ".py" else []
        sources.setdefault(rel.name, set()).update([rel.name, *stem])
        if "scripts" in (parts if folder else parts[:-1]) and (folder or path_class(rel.as_posix(), False)["code"]):
            fixed.update(PLAN_SCRIPTS_TESTS)
        if not folder and rel.suffix == ".md":
            fixed.add("test_docs.py")
    if not sources:
        return files, None
    tests = where / "tests"
    every, unread = [], []
    for item in sorted(tests.glob("test_*.py")) if tests.is_dir() else []:
        try:
            if not stat.S_ISREG(item.stat().st_mode):
                continue
        except OSError as exc:
            if exc.errno in NOT_THERE:
                continue
            unread.append(item.name)  # a file that cannot be stat'ed joins: leaving it out is the risk
        every.append(item.name)
    words = sorted(set().union(*sources.values()), key=lambda w: (-len(w), w))  # the longer word first
    word = re.compile("(?<![A-Za-z0-9_])(?:" + "|".join(map(re.escape, words)) + ")(?![A-Za-z0-9_])")
    unread = [t for t in unread if t not in files]
    named, matched = [], set()
    for test in every:
        if test in files or test in unread:
            continue
        try:
            found = set(word.findall((tests / test).read_text(encoding="utf-8")))
        except (OSError, UnicodeError):  # a file that cannot be read joins: leaving it out is the risk
            unread.append(test)
            continue
        if found:
            named.append(test)
            matched.update(n for n, ws in sources.items() if ws & found)
    whole = [t for t in sorted(fixed) if t in every and t not in files and t not in named and t not in unread]
    added = sorted(named + unread + whole)
    if not added:
        return files, None
    why = []
    if named:
        many = len(named) > 1
        why.append(f"{len(named)} test file{'s' * many} that name{'' if many else 's'} "
                   f"{', '.join(n for n in sources if n in matched)}")
    if unread:
        why.append(f"{len(unread)} test file{'s' * (len(unread) > 1)} that cannot be read")
    if whole:
        why.append(", ".join(whole))
    line = f"plan: C1 adds {one_line(', and '.join(why))}"
    out = files + added
    held = len(set(every) | set(files) | planned)  # a planned test file not made yet is one the tree will hold
    if 2 * len(out) > held or not all(PLAN_TEST.fullmatch(t) for t in added):
        return None, (f"{line}; that is {len(out)} of {held} test files (more than half, or a name --only cannot "
                      f"take), so C1 runs every test file (no --only); close this order with --timeout "
                      f"{PLAN_WHOLE_TIMEOUT}")
    return out, line


def plan_template(area: str, name: str, grade: str, reason: str, role: str, write: str, tree: str, branch: str,
                  prior, rows: list) -> str:
    """The order template's text: the header block the engine fills, the sections the main session fills."""
    lines = [f"{KO_LABELS['title']} <<title>>", "",
             f"{KO_LABELS['header']} {area} · {KO_LABELS['grade']} {grade} · {KO_LABELS['stage']} "
             f"{KO_WORDS['implementation']}",
             f"{KO_LABELS['goal']} <<goal>> {KO_LABELS['clause']}<<clause>>",
             f"{KO_LABELS['grade_reason']} {reason}",
             f"{KO_LABELS['role']} {role}",
             f"{KO_LABELS['write_list']} {write}"]
    if tree != ".":
        lines.append(f"{KO_LABELS['tree']} `{tree}`({KO_WORDS['branch']} `{branch}`)")
    if prior:
        lines.append(f"{KO_LABELS['prior']} `{prior}`")
    if grade == "④":
        lines.append(f"- {UPGRADE_ENGLISH} 1")  # the Agent gate asks it of the upgrade tier (devenv-requires-line)
    lines += ["", KO_WORDS["context_heading"], "", "<<context>>", "", KO_WORDS["decisions_heading"], "",
              "<<decisions>>", "", KO_LABELS["closure"], "", *rows, "", KO_WORDS["return_heading"], ""]
    lines += [ln.format(decisions=KO_LABELS["decisions"], better=KO_LABELS["better"])
              for ln in KO_WORDS["return_lines"]]
    return "\n".join(lines) + "\n"


def plan(folder: Path, name: str, tree: str, given: str, raised, dry: bool, home) -> tuple:
    """`plan`: (exit code, lines). The area and name are checked as O1 and O2 check an order's place, the proposed
    grade is check_grade's of the write list built from `tree` and `given` (read from the template's bytes, never
    from a file), the template is checked from its bytes with SAMPLES in its placeholders, and only a template that
    fails nothing but its goal verdict, not written yet or with H left on its latest round (o.held, told in a note), is
    written, once, to `<area>/<name>-order.md`."""
    why = plan_name_problem(name)
    if why:
        return EXIT_USAGE, [f"plan: {why}"]
    paths = [p.strip() for p in given.split(",")]
    if any(not p or "`" in p or any(unicodedata.category(c) in LINE_BREAKERS for c in p) for p in paths):
        return EXIT_USAGE, ["plan: --paths takes paths split by ',' with no empty one, backtick or control character"]
    paths = list(dict.fromkeys(paths))
    if tree.startswith("~"):  # fix pass F6: no shell expands a run row, so a `~` tree is written expanded everywhere
        try:
            tree = str(Path(tree).expanduser())
        except RESOLVE_ERRORS as exc:
            return EXIT_USAGE, [f"plan: --tree {one_line(tree)} cannot be resolved ({type(exc).__name__})"]
    if PLAN_TREE_BAD.search(tree) or any(unicodedata.category(c) in LINE_BREAKERS for c in tree):
        return EXIT_USAGE, ["plan: --tree takes one path with no space, quote, backslash, backtick or control "
                            "character (or . for the engine repository)"]
    if not folder.is_dir():
        return EXIT_USAGE, [f"plan: not a folder: {one_line(folder)}"]
    rules = load_sibling("rules_layer")
    found = rules.describe_paths(folder, home, main_worktree=True)
    problem = rules.strict_problem(found, folder, key="records_root", main_worktree=True)
    if problem:
        raise Stop(f"plan: records_root does not resolve for {one_line(folder)}: {problem}")
    top = Path(found["toplevel"]).resolve()
    records_rel, improve_rel = found["values"]["records_root"][0], found["values"]["improve_root"][0]
    records, here = top / records_rel, folder.resolve()
    state = (top / improve_rel / "state").resolve()
    if here.parent != records.resolve():
        return EXIT_USAGE, [f"plan: {one_line(folder)} is not an area folder directly under records_root ({records})"]
    if not load_sibling("records").AREA_RE.fullmatch(here.name):
        return EXIT_USAGE, [f"plan: area {one_line(here.name)!r} is not [a-z][a-z0-9_-]{{0,39}}"]
    if here == state or state in here.parents:
        return EXIT_USAGE, [f"plan: area folder {here} is the state folder of improve_root"]
    area = here.name
    path = records / area / f"{name}{ORDER_SUFFIX}"
    rel = PurePosixPath(records_rel, area, path.name).as_posix()
    if os.path.lexists(path):
        return EXIT_FAIL, [f"plan: {rel} exists; plan does not overwrite an order"]
    # fix pass F3: seals share one name space across areas, so a seal of this name another area owns (or one that
    # cannot be read) leaves a template of this name that can never be sealed here
    sealed_at = top.joinpath(improve_rel, *SEAL_PARTS, f"{name}.json")
    try:  # a seal folder that cannot be read (no permission, a file in its place) is a seal that cannot be read
        os.lstat(sealed_at)
        seal = read_seal(sealed_at)
    except FileNotFoundError:
        seal = None
    except OSError:
        seal = "broken"
    if seal == "broken":
        return EXIT_FAIL, [f"plan: the seal {name}.json of this name cannot be read; an order of this name cannot be "
                           f"sealed (choose another name)"]
    if isinstance(seal, dict) and seal.get("area") != str(records / area):
        return EXIT_FAIL, [f"plan: the seal {name}.json of this name belongs to {one_line(seal.get('area'))}; an order "
                           f"of this name cannot be sealed in this area (choose another name)"]
    try:  # read as the order reads its tree (tree_path): relative to the toplevel
        named = Path(tree).expanduser()
        where = top if tree == "." else (named if named.is_absolute() else top / named).resolve()
    except RESOLVE_ERRORS as exc:
        return EXIT_USAGE, [f"plan: --tree {one_line(tree)} cannot be resolved ({type(exc).__name__})"]
    # fix pass F2: a path that is a folder of the tree is written with its `/`, as the close covers what is under it
    # only then (allowed_in); a tree not made yet is read in this repository, which the worktree is made from;
    # F5: a path that cannot be resolved (`~` of no user) is a usage error
    base = where if os.path.lexists(where) else top
    listed = []
    for p in paths:
        try:
            full = Path(p).expanduser()
            folder_item = not p.endswith("/") and (full if full.is_absolute() else base / full).is_dir()
        except RESOLVE_ERRORS as exc:
            return EXIT_USAGE, [f"plan: --paths item {one_line(p)} cannot be resolved ({type(exc).__name__})"]
        listed.append(p + "/" if folder_item else p)
    paths = list(dict.fromkeys(listed))
    branch = branch_of(where) if where.is_dir() else None
    branch = branch if branch and re.fullmatch(BRANCH_NAME, branch) else "<<branch>>"
    files, added = [], None
    if (where / "scripts" / "test_runner.py").is_file():
        files, added = plan_more(where, paths, plan_tests(where, paths))
    ret = PurePosixPath(records_rel, area, f"{name}{RETURN_SUFFIX}").as_posix()
    items = [f"`{p}`" for p in paths] + [f"{KO_WORDS['branch']} `{branch}`({KO_WORDS['commit']} 1{KO_WORDS['count']})"]
    if tree != "." and not os.path.lexists(where):  # fix pass F1: the worktree the lane makes is a write list item
        items.append(f"worktree `{tree}`({KO_WORDS['new']})")
    engine = f"({KO_WORDS['engine_repo']})"
    write = (f"{engine} {' · '.join(items + [f'`{ret}`'])}" if tree == "." else
             f"(worktree `{tree}` {KO_WORDS['inside']}) {' · '.join(items)} ; {engine} `{ret}`")

    def build(grade, reason, role=ROLE_HOLDER, live=False):
        prior = PurePosixPath(records_rel, area, f"{name}-goal-verdict.md").as_posix() if grade in "③④" else None
        runner = f"`uv run --no-project --directory {tree} python scripts/test_runner.py --root ."
        rows = [("run", f"{runner}`" if files is None else f"{runner} --only {' '.join(files)}`" if files else
                 TEST_HOLDER.format(tree=tree), "exit 0")]
        if tree != ".":
            rows.append(("run", f"`git -C {tree} branch --show-current`", f"`{branch}`"))
        if grade != "①":
            rows.append(("verdict", f"`{PurePosixPath(records_rel, area, f'{name}-verdict.md').as_posix()}`", "H 0"))
        if grade == "④":
            rows.append(("verdict", f"`{PurePosixPath(records_rel, area, f'{name}-judge-verdict.md').as_posix()}`",
                         "H 0"))
        if live:
            rows.append(("live", f"`{branch}`", "green >= <<live-scenarios>>"))
        rows = [f"- C{n} · {kind}: {body} → {expect}" for n, (kind, body, expect) in enumerate(rows, 1)]
        if files is None:  # the close needs more than DEFAULT_TIMEOUT for every test file; no `- ` row, so no check
            rows.insert(1, KO_WORDS["whole_c1"].format(timeout=PLAN_WHOLE_TIMEOUT))  # reads it as one
        # the role line: the grade's implementation lane from the lanes (rolelane), else the placeholder to fill
        return plan_template(area, name, grade, reason, role, write, tree, branch, prior, rows), prior

    # the proposed grade: the write list line of a first template, read by check_grade as `dispatch order` reads it
    first = Order(path, home, build("④", "-")[0].encode("utf-8"))
    probe = []
    check_header(first, probe)
    check_grade(first, probe)
    live, on = live_paths(first, probe)
    if live and on != {branch}:
        probe.append(f"order: {plural(live, 'live path')} (## live-gate) not only in the tree {tree}; plan writes one "
                     f"live row, for the branch of --tree")
    notes = [f"plan: note: {one_line(n)}" for n in first.gate_notes]
    proposed, reason = first.proposal or (None, "")
    if probe or proposed is None:
        return EXIT_FAIL, notes + [f"plan: {ln[len('order: '):] if ln.startswith('order: ') else ln}"
                                   for ln in probe or ["order: the grade cannot be proposed"]]
    grade = proposed
    if raised is not None and GRADES.index(raised) < GRADES.index(proposed):
        return EXIT_FAIL, notes + [f"plan: --raise {raised} is below the proposed grade {proposed} ({reason}); plan "
                                   f"does not lower a grade (write the template, then lower its header grade with "
                                   f"one line {KO_LABELS['lowered']} <reason>)"]
    if raised is not None and raised != proposed:
        grade = raised
    role, lane_lines = plan_lanes(top, home, grade)
    text, prior = build(grade, reason if grade == proposed else f"{reason}; raised to {grade} (--raise)",
                        role or ROLE_HOLDER, bool(live))
    # the self check (P4): the template's bytes with a sample value in each placeholder, never a file
    sample = text
    for holder, value in SAMPLES.items():
        sample = sample.replace(holder, value)
    failures, o = check_order(path, home, raw=sample.encode("utf-8"))
    waits = f"order: {PRIOR_MISSING.format(path=prior)}" if prior else None
    left = [ln for ln in failures if ln != waits]
    if o.proposal != first.proposal:
        left.append(f"the proposed grade of the checked template {o.proposal} differs from {first.proposal}")
    if o.held and left == [o.held[2]]:  # the next goal review needs the order: H left holds the seal, not the plan
        left = []
        opens = ("only after a recorded round with H 0" if grade == "④" else
                 f"after a recorded round with H 0, or once the main note {MAIN_NOTE_PREFIX}{name}.md is there and the "
                 f"round ledger holds this round")
        notes.append(f"plan: note: goal verdict {one_line(o.held[0])} has H {o.held[1]} left; the order is sealed "
                     f"{opens}")
    if left:
        env = set(o.env)
        return EXIT_FAIL, notes + [ln if ln in env else f"plan: engine defect: the template fails the order check: {ln}"
                                   for ln in left] + [f"plan: FAIL {len(left)} (nothing written)"]
    procedure = []
    for step, confirm in PLAN_STEPS[grade]:
        line = f"procedure: {step}{' (+1 confirm)' if confirm else ''}"
        if step == "second-judgment":  # fix pass F4: the confirming round stays whether the lane is read or not
            line += f" {plan_second(top, home) or 'unavailable'}"
        procedure.append(line)
    out = notes + grade_line(o) + procedure + lane_lines + ([added] if added else [])
    if dry:
        return 0, out + [f"plan: DRY-RUN PASS {name} (nothing written)", text[:-1]]
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return EXIT_FAIL, notes + [f"plan: {rel} exists; plan does not overwrite an order"]
    except OSError as exc:
        raise Stop(f"plan: cannot write {rel} ({type(exc).__name__})")
    try:
        write_all(fd, text.encode("utf-8"))
    except OSError as exc:
        os.close(fd)
        path.unlink(missing_ok=True)  # the file this call made, not whole: nothing is left half written
        raise Stop(f"plan: cannot write {rel} ({type(exc).__name__})")
    os.close(fd)
    return 0, out + [f"plan: PASS {name} ({rel} written)"]


# `plan --role` (revplan): the review key ending of each role, and the fixed second line it prints. That line leaves
# the return to the lane's definition and never says an order may not write the return rules again.
ROLE_ENDINGS = {"review": "", "judge": "-judge", "goal": "-goal"}
STRUCTURE_ROLE = "structure"  # `plan --role structure` (structplan): plan_structure, for the main session
ROLE_RETURN = ("Return: the `## Return` section of the lane's agent definition sets the return when the lane's type "
               "is a review type that reads the `Verdict file:` line; an order that writes the return rules again "
               "keeps line 2 as `H n · M n · L n`.")
# A tab and every character str.splitlines() ends a line at; a printed path holding one is refused (plan_role).
PATH_BREAKS = frozenset("\t\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")


def plan_role(folder: Path, name: str, role: str, home=None) -> tuple:
    """`plan --role`: (exit code, lines). The `Verdict file:` line of the next round of the role's review key in the
    area folder (review_rounds.key_of reads the keys of its regular files: round 1 is `<key>-verdict.md`, round n
    `<key>-verdict.r<n>.md`, the next one after the largest there) and ROLE_RETURN. Reads the folder, writes nothing.
    It prints only what the Agent gate takes before it reserves a round (a key review_rounds.KEY_RE takes, a path with
    no tab or line break) and a place it saw free; anything it cannot read or check is a usage error with its reason.
    `--role structure` prints plan_structure's lines instead (`home`: the `--home` of the call) and takes the units
    review_rounds.structure_unit_problem takes, not the order name rule."""
    if role not in ROLE_ENDINGS and role != STRUCTURE_ROLE:
        return EXIT_USAGE, [f"plan: --role takes review, judge or goal, or structure for the main session, not "
                            f"{one_line(role)!r}"]
    rr = load_sibling("review_rounds")
    why = rr.structure_unit_problem(name) if role == STRUCTURE_ROLE else plan_name_problem(name)
    if why:
        return EXIT_USAGE, [f"plan: {why}"]
    key = name + (rr.STRUCTURE_ENDING if role == STRUCTURE_ROLE else ROLE_ENDINGS[role])
    if not rr.KEY_RE.fullmatch(key):
        return EXIT_USAGE, [f"plan: {key} is not a review key the Agent gate takes (a letter or digit first, at most "
                            f"200 characters)"]
    try:
        if not folder.is_dir():
            return EXIT_USAGE, [f"plan: not a folder: {one_line(folder)}"]
        here = folder.resolve()
    except RESOLVE_ERRORS as exc:
        return EXIT_USAGE, [f"plan: not a folder: {one_line(folder)} ({type(exc).__name__})"]
    if role == STRUCTURE_ROLE:
        return plan_structure(rr, here, name, home)
    last = 0
    try:
        for entry in os.listdir(here):
            if rr.key_of(Path(entry)) != key or not stat.S_ISREG(os.lstat(here / entry).st_mode):
                continue
            numbered = re.fullmatch(r".+-verdict\.r([1-9][0-9]*)\.md", entry)
            last = max(last, int(numbered.group(1)) if numbered else 1 if entry == f"{key}-verdict.md" else 0)
    except RESOLVE_ERRORS as exc:
        return EXIT_USAGE, [f"plan: the area folder {one_line(here)} cannot be read ({type(exc).__name__})"]
    target = here / (f"{key}-verdict.r{last + 1}.md" if last else f"{key}-verdict.md")
    if any(c in PATH_BREAKS for c in str(target)):  # at any place: a break at the end splits the printed line too
        return EXIT_USAGE, [f"plan: the area folder {one_line(here)} holds a tab or line break; the Agent gate "
                            f"refuses such a verdict path"]
    try:
        os.lstat(target)
    except FileNotFoundError:
        return 0, [f"Verdict file: {target}", ROLE_RETURN]
    except RESOLVE_ERRORS as exc:
        return EXIT_USAGE, [f"plan: whether {one_line(target)} is free cannot be checked ({type(exc).__name__})"]
    return EXIT_USAGE, [f"plan: the name {target.name} in {one_line(here)} is held by an entry not counted as a round "
                        f"of {key} (a folder, a link, a name that differs only in case, or one made after the folder "
                        f"was read)"]


def plan_structure(rr, here: Path, name: str, home) -> tuple:
    """`plan --role structure`: (exit code, lines) for unit `name` with the area folder `here` (resolved): the
    `Verdict file:` line of the unit's next structure verdict, the folder and review_rounds.unit_state's
    `next_verdict` (the name the structure gate and the record read from the ledger, not the files there), then
    review_rounds.STRUCTURE_RETURN_RULES, then the return template (one `<<...>>` form of placeholder): line 1 in its
    two forms, line 2, a finding line per H of each counted verdict, the common cause, two options and the pick, each
    line from line 3 on ending in a method mark slot. The ledger is the one of the repository holding the current
    folder, as the structure gate (hook_agent, state_location(cwd)) and `review record <cwd>` read it, wherever the
    area folder is; the state is the one of the key `<name>-structure`, so its unit is `name` itself. A ledger it
    cannot read, a unit that does not stand (`standing`) or an entry at the path is a usage error with one line;
    writes nothing."""
    try:
        top, state = rr.state_location(Path.cwd(), home)
        rows = rr.read_rows(state / rr.LEDGER_NAME, top)
    except rr.Stop as exc:
        return EXIT_USAGE, [f"plan: the round ledger cannot be read for {name}: {one_line(exc.reason)}"]
    except OSError as exc:  # the current folder is gone
        return EXIT_USAGE, [f"plan: the round ledger cannot be read for {name}: the current folder cannot be read "
                            f"({type(exc).__name__})"]
    st = rr.unit_state(rows, name + rr.STRUCTURE_ENDING)
    if not st["standing"]:
        return EXIT_USAGE, [f"plan: {name} does not need a structure review: {len(st['counted'])} verdicts with H "
                            f"above 0 since its last structure review, and it needs {rr.STRUCTURE_AT}"]
    target = here / st["next_verdict"]
    if any(c in PATH_BREAKS for c in str(target)):
        return EXIT_USAGE, [f"plan: the area folder {one_line(here)} holds a tab or line break; the Agent gate "
                            f"refuses such a verdict path"]
    try:
        os.lstat(target)
    except FileNotFoundError:
        pass
    except RESOLVE_ERRORS as exc:
        return EXIT_USAGE, [f"plan: whether {one_line(target)} is free cannot be checked ({type(exc).__name__})"]
    else:
        return EXIT_USAGE, [f"plan: {one_line(target)} is already there; a structure verdict is recorded only from "
                            f"its saved return, and the record refuses while an entry is at that path"]
    ko, mark = rr.KO_STRUCTURE, " (<<method mark>>)"
    template = [f"<<{ko['found']}|{ko['none']}>>", "H <<n>> · M <<n>> · L <<n>>"]
    template += [f"{ko['finding']} {row[0]} r{row[1]} · <<finding>>{mark}" for row in st["counted"]
                 for _ in range(row[2])]
    template += [f"{ko['cause']} <<cause>>{mark}"]
    template += [f"{ko['option']} {n}: <<option>> · {ko['cost']} <<cost>>{mark}" for n in (1, 2)]
    template += [f"{ko['pick']} <<{ko['option']} n, or with {ko['none']} what to do>>{mark}"]
    return 0, ([f"Verdict file: {target}", *rr.STRUCTURE_RETURN_RULES,
                "Return template (replace each <<...>>; line 1 takes one of its two forms):"] + template)


USAGE = ("usage: dispatch_check.py order <order file> [--dry-run | --reseal <reason>] [--home <dir>]\n"
         "       dispatch_check.py close <order file> [--judged C<n>[,C<n>...]] [--order-amended] "
         "[--timeout <seconds>] [--sorted <key>[,<key>...] --reason <text>] "
         "[--triage r<round>:<commit | TD-n>=<H numbers>[,...]] [--dry-run] [--home <dir>]\n"
         "       dispatch_check.py close <order file> --abandon --reason <text> [--home <dir>]\n"
         "       dispatch_check.py merge <order file> [--dry-run] [--home <dir>]\n"
         "       dispatch_check.py live record <order file> <result file> [--home <dir>]\n"
         "       dispatch_check.py plan <area folder> <name> --tree <worktree | .> --paths <path>[,<path>...] "
         "[--raise <grade>] [--dry-run] [--home <dir>]\n"
         "       dispatch_check.py plan <area folder> <name> --role review|judge|goal|structure [--dry-run] [--home <dir>]\n"
         "       dispatch_check.py audit <area folder> [--home <dir>]")
TAKES = {"order": {"--dry-run", "--reseal"},
         "close": {"--judged", "--order-amended", "--timeout", "--sorted", "--reason", "--abandon", "--dry-run",
                   "--triage"},
         "merge": {"--dry-run"}, "live": set(),
         "plan": {"--tree", "--paths", "--raise", "--role", "--dry-run"}, "audit": set()}
PLAN_VALUES = ("--tree", "--paths", "--raise", "--role")  # each given once (a second one is a usage error)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    home, rest, seen, planned = None, [], set(), {}
    reseal, judged, timeout, sorted_keys, reason, triage = None, set(), DEFAULT_TIMEOUT, set(), None, None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--role" and rest[:1] != ["plan"]:  # an option of `plan` only, after its word, as at 8306072 elsewhere
            print(f"dispatch_check: unknown option {arg}\n{USAGE}", file=sys.stderr)
            return EXIT_USAGE
        if arg in ("--home", "--reseal", "--judged", "--timeout", "--sorted", "--reason", "--triage", *PLAN_VALUES):
            if i + 1 >= len(args) or not args[i + 1]:
                print(f"dispatch_check: {arg} needs a value\n{USAGE}", file=sys.stderr)
                return EXIT_USAGE
            value, i = args[i + 1], i + 2
            if arg == "--home":
                home = Path(value)
                continue
            if arg in PLAN_VALUES:
                grade = GRADES[int(value) - 1] if value in ("1", "2", "3", "4") else value
                if arg in planned or (arg == "--raise" and grade not in tuple(GRADES)):
                    takes = " and takes ① to ④ or 1 to 4" if arg == "--raise" else ""
                    print(f"dispatch_check: {arg} is given once{takes}\n{USAGE}", file=sys.stderr)
                    return EXIT_USAGE
                planned[arg] = grade if arg == "--raise" else value
                seen.add(arg)
                continue
            if arg in ("--reseal", "--reason") and any(unicodedata.category(c) in LINE_BREAKERS for c in value):
                print(f"dispatch_check: {arg} takes one line without control characters\n{USAGE}", file=sys.stderr)
                return EXIT_USAGE
            if arg == "--reseal":
                reseal = value
            elif arg == "--sorted":
                sorted_keys |= {k.strip() for k in value.split(",") if k.strip()}
            elif arg == "--reason":
                reason = value
            elif arg == "--triage":
                again, triage = triage is not None, triage_of(value)
                if again or triage is None:
                    print(f"dispatch_check: --triage takes one value, once: r<round>:<commit | TD-n>=<H numbers>[,...], "
                          f"such as r1:69afde1=H1-H4+H6,TD-118=H5/stall\n{USAGE}", file=sys.stderr)
                    return EXIT_USAGE
            elif arg == "--judged":
                for part in value.split(","):
                    if not re.fullmatch(r"C[1-9][0-9]*", part.strip()):
                        print(f"dispatch_check: --judged takes C<n> numbers, not {part!r}\n{USAGE}", file=sys.stderr)
                        return EXIT_USAGE
                    judged.add(part.strip())
            else:
                if not value.isdigit() or int(value) < 1:
                    print(f"dispatch_check: --timeout takes whole seconds above 0\n{USAGE}", file=sys.stderr)
                    return EXIT_USAGE
                timeout = int(value)
            seen.add(arg)
            continue
        if arg in ("--dry-run", "--order-amended", "--abandon"):
            seen.add(arg)
        elif arg.startswith("-"):
            print(f"dispatch_check: unknown option {arg}\n{USAGE}", file=sys.stderr)
            return EXIT_USAGE
        else:
            rest.append(arg)
        i += 1
    abandoning = "--abandon" in seen
    plan_call, live_call = rest[:1] == ["plan"], rest[:2] == ["live", "record"]
    if len(rest) != (4 if live_call else 3 if plan_call else 2) or rest[0] not in TAKES or \
            (rest[0] == "live" and not live_call) or not seen <= TAKES[rest[0]] or \
            (plan_call and ("--role" in seen) == bool({"--tree", "--paths", "--raise"} & seen)) or \
            (plan_call and "--role" not in seen and not {"--tree", "--paths"} <= seen) or \
            {"--dry-run", "--reseal"} <= seen or \
            (seen != {"--abandon", "--reason"} if abandoning else ("--sorted" in seen) != ("--reason" in seen)):
        print(USAGE, file=sys.stderr)
        return EXIT_USAGE
    dry = "--dry-run" in seen
    if plan_call:  # fix pass F5: an argument plan cannot read is a usage error with its reason, never a traceback
        given = [*rest[1:], *planned.values()]
        if any(unicodedata.category(c) == "Cs" for text in given for c in text):
            print("plan: an argument holds a character that cannot be written as UTF-8 (bytes that are not UTF-8 in "
                  "a name); nothing is written")
            return EXIT_USAGE
        try:
            Path(rest[1]).expanduser()
        except RESOLVE_ERRORS as exc:
            print(f"plan: the area folder {one_line(rest[1])} cannot be resolved ({type(exc).__name__})")
            return EXIT_USAGE
    target = Path(rest[2 if live_call else 1]).expanduser()
    target = target if target.is_absolute() else Path.cwd() / target
    try:
        if live_call:
            code, lines = live_record(target, Path.cwd() / rest[3], home)
            print("\n".join(lines))
            return code
        if rest[0] == "audit":
            if not target.is_dir():
                print(f"audit: not a folder: {target}", file=sys.stderr)
                return EXIT_USAGE
            code, lines = audit(target, home)
            print("\n".join(lines))
            return code
        if rest[0] == "close":
            code, lines = (abandon(target, home, reason) if abandoning else
                           close(target, home, judged, "--order-amended" in seen, timeout, sorted_keys, reason, dry,
                                 triage))
            print("\n".join(lines))
            return code
        if rest[0] == "merge":
            code, lines = merge_order(target, home, dry)
            print("\n".join(lines))
            return code
        if plan_call and "--role" in seen:  # the same lines with --dry-run: it writes nothing either way
            code, lines = plan_role(target, rest[2], planned["--role"], home)
            print("\n".join(lines))
            return code
        if plan_call:
            code, lines = plan(target, rest[2], planned["--tree"], planned["--paths"], planned.get("--raise"), dry,
                               home)
            print("\n".join(lines))
            return code
        failures, o = check_order(target, home)
        elsewhere = repository_problem(o, Path.cwd())
        if elsewhere and dry:
            print(f"order: note: {elsewhere} (without --dry-run this fails)")
        elif elsewhere:
            failures.insert(0, f"order: {elsewhere}")
        notes = [f"order: note: {one_line(n)}" for n in o.gate_notes]  # G2: a user layer section is not read
        grade = grade_line(o)  # G5: right after the PASS line or the last failure line
        warnings = warnings_of(o)  # after every other line, and never a reason for another exit code
        if failures:
            print("\n".join(notes + failures + grade + warnings))
            return EXIT_FAIL
        warnings = warnings + tree_branch_warnings(o)  # D3 only beside a pass: a refused order is fixed first
        if dry:
            note = [] if git_quiet(o.top, "check-ignore", "-q", "--", str(seal_dir(o) / f"{o.name}.json")) == 0 else [
                f"order: note: improve_root must be git-ignored ({shown(o, o.improve)}); without --dry-run this "
                f"writes no seal and exits 3"]
            print("\n".join(notes + note + [f"order: PASS {o.name}"] + grade + warnings))
            return 0
        code, lines = seal_order(o, reseal)
        lines = (notes + lines + (grade if code != EXIT_CONFIG else []) + (sealed_note(o) if code == 0 else [])
                 + warnings)
    except Stop as exc:
        print(str(exc))
        return EXIT_CONFIG
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("dispatch_check.py", main) if usage_log else main())
