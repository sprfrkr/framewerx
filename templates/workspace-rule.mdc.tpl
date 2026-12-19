---
description: {{SHORT_DESCRIPTION}}
alwaysApply: true
---

# {{TITLE}} (`{{SLUG}}`)

Use this reference library ONLY when the task involves {{DOMAIN_SCOPE_FRAGMENT}}. Do not apply it to unrelated backend, infrastructure, or out-of-domain tasks.

Resolve all paths from the directory containing `manifest.json` (`slug: "{{SLUG}}"`). Never assume the first `Insights.md` in a multi-root workspace belongs to `{{SLUG}}`.

## Fast Procedure
1. Read `AGENTS.md` and `Insights.md` inside this `{{SLUG}}` root (plus `analysis/HOW-TO-RUN.md` for full briefs).
2. Inspect the consuming project's actual artifacts (files, assets, comps, code, or docs) first. Separate observed, implemented, inferred, and missing facts.
3. Query relevant claims without loading the full archive:
   `python3 "<library_root>/scripts/query_atoms.py" brief "<question>" --limit 5 --explain --json`
   (Fallback without CLI: pick 1–3 rows in `analysis/symptom-router.md` or `analysis/task-router.md`, inspect `first_read_ids` in `insights/atoms.jsonl` by exact `"id"`, and check `insights/reconciliation.md`.)
4. Inspect `related <id>`, `evidence <id>`, and conflicts before applying consequential advice. Treat `Low-confidence lexical match` warnings as scope signals—never force off-domain citations.
{{VISUAL_FAST_STEP}}5. Check every boundary against real workspace facts (`applies`, `blocked`, `needs evidence`, `outside scope`). Cite `{{SLUG}}:<atom-id>`, triggering fact, falsifier, and timestamped link for decisive evidence.
6. Never write project data into or modify files inside `{{SLUG}}`.
