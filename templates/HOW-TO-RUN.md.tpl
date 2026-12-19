# How to Run (`{{SLUG}}`)

Use the shortest procedure that fits the request. Never force a full diagnostic brief for a simple terminology lookup.

## Request Modes
1. **Look up or explain:** Run `query_atoms.py search "<term>"` or `get <id> --full`, inspect `taxonomy/concepts.json` (`confused_with`), and answer with the distinction, one grounded example if supported, and `{{SLUG}}:<id>` + timestamp.
2. **Diagnose or decide:** Gather targeted facts (`analysis/intake.md`), run `query_atoms.py brief "<symptom>" --limit 5 --explain` (and check `analysis/symptom-router.md`), inspect `related <id>`, `evidence <id>`, and `insights/reconciliation.md`, verify boundaries, and output using `analysis/output-template.md`.
3. **Design or implement:** Run `query_atoms.py brief "<task>"` + `analysis/task-router.md` + matching `analysis/playbooks/*.md` (if present). Ground steps in verified workspace paths, prerequisites, edge cases, and acceptance checks.
4. **Audit or challenge:** Query both supporting and opposing evidence (`related <id>` for `contrasts`/`qualifies`, plus `insights/reconciliation.md`). Surface hidden assumptions, failure modes, and the smallest disconfirming check.

## Command Quick Reference
(`timeout` is optional on shells that provide GNU coreutils; `scripts/query_atoms.py` uses bounded SQLite timeouts internally.)
```bash
# Exact ID lookup (active, retired, or leading-hyphen IDs)
python3 scripts/query_atoms.py get <id> [<id> ...] [--full] [--json]

# Plain-language search across all homes
python3 scripts/query_atoms.py search "<plain language>" [--kind ...] [--home ...] [--limit 5] [--explain] [--json]

# Multi-route + weighted FTS5 + 1-hop related + conflict brief
python3 scripts/query_atoms.py brief "<decision or symptom>" [--limit 5] [--explain] [--json]

# Inspect forward + reverse links (implements, requires, measures, qualifies, contrasts, supports, supersedes)
python3 scripts/query_atoms.py related <id> [--json]

# Inspect verbatim passage, timed cues, speaker role & timestamp URL
python3 scripts/query_atoms.py evidence <id> [--json]

# Bounded browse of one taxonomy home
python3 scripts/query_atoms.py home <category/subcategory> [--limit 20] [--offset 0] [--json]
```

## No-CLI / Degraded Mode Fallback
If `python3` or SQLite FTS5 is unavailable:
1. Pick 1 primary + up to 2 related rows in `analysis/symptom-router.md` or `analysis/task-router.md`.
2. Open the named `taxonomy/<cat>/<subcat>/index.md` or use the router's `first_read_ids`.
3. Search `insights/atoms.jsonl` strictly by exact `"id": "<id>"`—never load the entire JSONL or `corpus/` into context.
4. Check `insights/reconciliation.md` for collisions and `insights/relations.jsonl` for neighbor links.
