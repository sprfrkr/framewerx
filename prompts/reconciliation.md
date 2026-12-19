# Cross-Source Reconciliation & Pattern Prompt (v1.0.0)

Use this rubric to author `insights/patterns.jsonl`, `insights/reconciliation.jsonl`, and `insights/reconciliation.md`.

## 1. Cross-Source Patterns (`insights/patterns.jsonl`)
Promote a pattern only when **at least 2 distinct sources (`independent_sources_count >= 2`)** assert compatible mechanisms:
- **Do NOT double-count shared anecdotes:** Check `evidence_group`. Three talks retelling the same famous case study or reusing the same demo count as **one** case example, not three independent empirical validations.
- Include `limiting_ids`: explicit boundary or exception atoms so popular patterns never hide rare caveats.
- State `conditions`, `variations`, and a concrete `operator_test`.

## 2. Reconciliation (`insights/reconciliation.jsonl` -> `insights/reconciliation.md`)
Whenever two active atoms appear to pull in opposite directions, state different scope conditions, use identical terms differently, or cite distinct local numbers:
1. **Never average numbers or soften disagreements.** Keep both claims intact with their exact numbers, units, and cohorts.
2. **Do not assume newer uploads override older talks.** Check whether context (stage, sector, funding, B2B vs consumer, market maturity) differs.
3. For each collision, record:
   - `atom_ids`: All colliding IDs (minimum 2).
   - `apparent_tension`: What looks contradictory on the surface.
   - `separating_condition`: Exact product fact (stage, motion, customer, funding, metric availability) that selects one branch over the other.
   - `resolution_status`: `scope_split`, `conditional_split`, or `unresolved_conflict`.
   - `discriminating_evidence`: What observation or test in the consuming product settles which side applies.
   - `do_not_average`: Explicit rule on what must NOT be blended.

When a consumer retrieves *either* side via `query_atoms.py get`, `brief`, or `related`, the conflict record surfaces automatically.
