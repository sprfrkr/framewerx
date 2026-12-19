# Evaluation & Release Gates

`framewerx` separates deterministic integrity checks from retrieval evaluation and enforces strict isolation between evaluation sets and library inputs.

## Strict Evaluation Isolation
Never copy evaluation questions, blind paraphrases, or expected atom IDs from `evaluations/` into:
- `prompts/`
- `taxonomy/concepts.json`
- `analysis/routes.json`
- `scripts/query_atoms.py` ranking code

See [`evaluations/README.md`](../evaluations/README.md) for the labeling protocol.

## Evaluation File Format
See [`evaluations/synthetic-eval-candidates.json`](../evaluations/synthetic-eval-candidates.json) for a runnable example:
- `positive_candidates[]`: labeled queries with `accepted_atom_ids` and optional `required_conflict_or_boundary_ids`.
- `negative_controls[]`: out-of-domain or unanswerable prompts verifying that `query_atoms.py` emits `Low-confidence lexical match` warnings and avoids inventing answers.
- Optional blind paraphrase file passed via `--blind-file`.

## Running Evaluations
```bash
framewerx evaluate --slug <slug> --eval-file evaluations/<slug>-eval-candidates.json
# With optional blind paraphrases:
framewerx evaluate --slug <slug> --eval-file evaluations/<slug>-eval-candidates.json --blind-file evaluations/<slug>-blind.json
```

`evaluate_reference.py` runs `scripts/query_atoms.py brief ... --limit 5 --explain --json` from a clean temporary working directory and reports:
1. Top-5 hit rate vs. a plain lexical keyword baseline on the same corpus.
2. Missing required conflict/boundary IDs across results, 1-hop neighbors, and reconciliation splits.
3. Negative-control warnings and returned IDs.

## Recommended Production Release Targets
- `100%` pass rate on `framewerx verify` (schema, quote/hash parity, acyclic graph, visual SHA-256 parity, no stray `tmp_media/`/`tmp_sheets/`, doc/frontmatter checks).
- `>= 90%` top-5 hit rate on `>= 18–20` labeled answerable queries.
- `100%` compliance on `>= 5` negative controls.
