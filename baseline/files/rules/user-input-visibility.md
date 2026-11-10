# Showing items that need user input (all projects)

Items the user must answer before work can go on are shown prominently and repeated until answered.

- Only when one or more items wait for the user, put a `🔴 Input needed` block at the very top of the report (progress report, return handling, heartbeat, reply to a completion notice). With zero items, write nothing.
- The block is a numbered list with three lines per item: ① what is asked, in one sentence ② the options, recommended one first with a one-line reason ③ an example answer (for example `1-b` or `item 3 confirmed`).
- Repeat the same item unchanged in every report until it is answered. Putting it only in the middle of the report body or inside a table is a violation.
- Ask a decision that blocks progress (one without whose answer the next lane cannot start) once more at the end of the report with an AskUserQuestion prompt. Write the prompt so it can be answered without reading the report: what, why, the recommendation, the options.
- Things that are not user input (the main session decides them and only reports them) do not go in the block. The main session never goes ahead with a default for an item in the block.
