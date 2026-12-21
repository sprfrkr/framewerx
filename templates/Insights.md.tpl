# Insights (`{{SLUG}}`)

Core structural facts, caption/evidence caveats, and interpretation rules for the `{{SLUG}}` reference library.

<!-- GENERATED:START -->
- **Library Root Identifier:** `manifest.json` (`slug: "{{SLUG}}"`, `schema_version: "1.0.0"`)
- **Snapshot Policy:** {{SNAPSHOT_SUMMARY}}
- **Storage Contract:** Canonical `insights/atoms.jsonl` + derived read-only `insights/atoms.db` (SQLite FTS5) + ID-only `taxonomy/` + `insights/relations.jsonl` + `insights/reconciliation.jsonl`.
{{CHANNELS_SECTION}}<!-- GENERATED:END -->

## 1. Source & Caption Caveats
{{CURATED_CAVEATS}}

## 2. Interpretation Invariants
- **Unknown != Universal:** When an atom's `applicability` field lists `[]` or `unknown`, check `boundary` and `operator_test` against the consuming project rather than assuming universal applicability.
- **Examples != Benchmarks:** Claims marked `evidence_type: "anecdote"` or `"illustration"`, and numbers tagged `rough_example` or `proposed_threshold`, must never be turned into expected target metrics for another project.
- **Repetition != Measured Lift:** Hearing the same case study across multiple videos (`evidence_group`) is one case, not multiple independent statistical proofs.
- **Degraded Mode:** If SQLite FTS5 is unavailable on a host, `scripts/query_atoms.py` reports `degraded_mode` and falls back to `insights/atoms.jsonl`. Without Python, follow `analysis/symptom-router.md` / `analysis/task-router.md` and search `insights/atoms.jsonl` by exact `"id"`.
