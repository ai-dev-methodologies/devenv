The tracked project file of this repository: facts every clone shares, read by the engine from the main worktree.
Only `## paths` and `## grade-gates` are read here; the local file `.claude/devenv.local.md` wins a section it holds.

## paths
records_root: .improve

## grade-gates
gate: scripts/dispatch_check.py
gate: scripts/hook_agent.py
gate: scripts/hook_read.py
gate: scripts/evidence_seal.py
gate: scripts/review_rounds.py
gate: scripts/lane_ledger.py
gate: scripts/publish_check.py
gate: scripts/records_move.py
gate: scripts/hook_return.py
gate: scripts/hook_context.py
gate: scripts/review_exempt.py
gate: scripts/agent_def.py
gate: scripts/rules_layer.py
gate: .claude/devenv.md
