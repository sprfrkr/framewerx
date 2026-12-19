# CLAUDE.md (`{{SLUG}}`)

This directory is a standalone, evidence-verified reference library for **{{TITLE}}**.

The canonical agent contract lives in [`AGENTS.md`](AGENTS.md) and [`Insights.md`](Insights.md). Read both before applying recommendations from this library, and never modify files inside this directory from a consuming project.

## Quick Commands (Python 3 stdlib only, read-only)
```bash
python3 scripts/query_atoms.py brief "<question>" --limit 5 --explain --json
python3 scripts/query_atoms.py search "{{SAMPLE_QUERY}}" --limit 5 --json
python3 scripts/query_atoms.py get <atom-id> --full --json
python3 scripts/query_atoms.py related <atom-id> --json
python3 scripts/query_atoms.py evidence <atom-id> --context-cues 2 --json
python3 scripts/query_atoms.py home "<category>/<subcat>" --limit 20 --json
```

## Non-Negotiable Rules
- Cite `{{SLUG}}:<atom-id>` with the triggering workspace fact, boundary, falsifier, and timestamped source URL.
- Treat `Low-confidence lexical match` warnings as scope signals rather than forcing off-domain citations.
{{VISUAL_FAST_STEP}}- When sibling libraries are mounted alongside `{{SLUG}}`, cite each by namespace and compare boundaries on real project facts without inventing a priority order.
