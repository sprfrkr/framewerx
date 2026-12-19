# Evaluations & Blind Testing Separation Policy

This directory holds **evaluation specifications, blind holdout protocols, and integration tests** used to measure the retrieval quality and boundary safety of compiled libraries.

## Strict Isolation Rule
1. **No prompt/index leakage:** Nothing in `evaluations/` may be copied into `prompts/`, `taxonomy/concepts.json`, `analysis/routes.json`, `analysis/playbooks/`, or ranking heuristics inside `scripts/query_atoms.py` or `builder/compile_library.py`.
2. **Independent ground-truth labeling:** Candidate questions (for example `evaluations/synthetic-eval-candidates.json` or your own `<slug>-eval-candidates.json`) are defined *before* router tuning. After sources are extracted and reviewed, an independent pass labels `accepted_atom_ids`, `required_conflict_or_boundary_ids`, and `expected_branches` without peeking at search rankings.
3. **Blind paraphrases:** Held-out rephrasings using completely different wording from the original queries ensure lexical overfitting cannot inflate scores.
4. **Release scoring targets:**
   - Answerable set (`>= 18–20` queries for production libraries): Measure top-5 distinct active atom IDs returned by `query_atoms.py brief` / `search`. Target: `>= 90%`.
   - Negative controls (`>= 5` queries): Excluded from positive hit-rate denominator and scored 100% pass/fail on `Low-confidence lexical match` warnings, abstention, scope-boundary enforcement, and zero invented figures.
   - Paired counterfactuals: Changing one material intake fact must alter the recommendation/blocked set cleanly without altering invariant citations.
