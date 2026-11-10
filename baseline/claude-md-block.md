<!--
devenv baseline block source: the lines scripts/baseline_sync.py writes into ~/.claude/CLAUDE.md
between the two HTML comment markers DEVENV:START version=<version> and DEVENV:END.

One entry per block line:
  id: <lower-case id>               names the line (a `- line: <id>` under `## baseline-skip` skips it)
  text: <the line as written>       exactly one per entry
  replaces: <an older line>         optional, repeatable; an older line this one stands for, exactly as
                                    it was written; sync removes it from outside the block
  more: <the next older line>       optional; the next line of the same older item (a wrapped list item)

Example:
  id: model-and-effort
  text: - Every Agent call states its model and effort.
  replaces: - Every agent call names a model and an effort.

Lines starting with `#`, blank lines and comments are ignored. With no entry, CLAUDE.md is never
opened. No line is listed yet: lines are added after the user picks them from the candidates.
-->
