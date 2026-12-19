---
description: {{SHORT_DESCRIPTION}}
alwaysApply: false
---

# {{TITLE}} (`{{SLUG}}`)

Consult the standalone `{{SLUG}}` reference library at `{{DEFAULT_LIBRARY_PATH}}` when the task involves {{DOMAIN_SCOPE_FRAGMENT}}.
(Update the path above if you relocate the library. Keep `alwaysApply: false` if `{{SLUG}}` is also attached as a workspace root; set `alwaysApply: true` only in a dedicated project where `{{SLUG}}` is not mounted as a separate workspace root.)

## Fast Procedure
1. Read `{{DEFAULT_LIBRARY_PATH}}/AGENTS.md` and `{{DEFAULT_LIBRARY_PATH}}/Insights.md`.
2. Check this consuming project's actual artifacts (files, assets, comps, code, or docs) first; distinguish observed, implemented, assumed, and missing facts.
3. Run a read-only query from this workspace:
   `python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" brief "<question>" --limit 5 --explain --json`
   (No-CLI fallback: open `{{DEFAULT_LIBRARY_PATH}}/analysis/symptom-router.md` or `{{DEFAULT_LIBRARY_PATH}}/analysis/task-router.md`, look up `first_read_ids` by exact `"id"` in `{{DEFAULT_LIBRARY_PATH}}/insights/atoms.jsonl`, and check `{{DEFAULT_LIBRARY_PATH}}/insights/reconciliation.md`.)
4. Check `related <id>` (forward/reverse links) and `evidence <id>` (timed passage + speaker role) before applying consequential claims. Respect `Low-confidence lexical match` warnings rather than forcing citations.
{{VISUAL_FAST_STEP}}5. Classify candidates (`applies`, `blocked`, `needs evidence`, `outside scope`), cite `{{SLUG}}:<atom-id>` + triggering fact + falsifier + timestamp link, and keep this library strictly read-only.
6. If sibling libraries are mounted, cite each by namespace and compare boundaries on real project facts rather than inventing a priority hierarchy.
