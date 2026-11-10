# CLAUDE.md block items

The items `/devenv:setup` offers for the `CLAUDE.md` block are in `baseline/claude-md-block.md`: one entry
per item with its `id`, `section` and `text`. Only the items the user chooses go into the block, and every
apply rewrites the whole block. Lines outside the block change only when the user picks them in
`/devenv:setup` (`--drop N:HASH`).
