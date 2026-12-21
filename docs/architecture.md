# Architecture

`framewerx` compiles raw video captions (and optional visual evidence) into a standalone, portable, six-layer decision library governed by [`contracts/reference-contract.md`](../contracts/reference-contract.md).

## Six Knowledge Layers
1. **Original Source Material (`corpus/`)** — Frozen catalog, raw tracks (`raw/*.vtt` / `*.json3`), clean paragraph-grouped transcripts (`<id>.md`), exact timed cue offset maps (`<id>.cues.json`), provenance (`source-reconciliation.md`), gap diagnostics (`gaps.md`), and optional hashed visuals (`visuals/<id>/`).
2. **Atomic Knowledge (`insights/`)** — Per-source extracts (`extracts/<id>.json`) compiled into canonical `atoms.jsonl`, `rejects.jsonl`, and `retired.jsonl`.
3. **Knowledge Relationships (`insights/relations.jsonl` + `atom_links`)** — Typed directed edges (`implements`, `requires`, `measures`, `qualifies`, `contrasts`, `supports`, `example_of`, `supersedes`) indexed bidirectionally by the compiler. `requires` and `supersedes` graphs must be acyclic.
4. **Cross-Source Patterns & Reconciliation (`patterns.jsonl`, `reconciliation.jsonl`, `reconciliation.md`)** — Shared-anecdote deduplication via `evidence_group` and explicit splits when sources disagree or narration conflicts with rendered frames.
5. **Decision Routes & Playbooks (`analysis/`, `taxonomy/`)** — Symptom/task entry routes (`routes.json`), concept disambiguation (`concepts.json` including `confused_with`), and Markdown indexes referencing IDs rather than duplicated prose.
6. **Project-Specific Application** — Generated inside *consuming* repos; published libraries stay strictly read-only.

## Staging, Immutable IDs & Atomic Publish
- **Work isolation:** All intermediate state lives inside `.build/<slug>/` (`config/`, `workspace/`, `batches/`, `reports/`, `staged/`, `backups/`, `tmp_media/`, `tmp_sheets/`).
- **Immutable IDs (`insights/id-registry.json`):** Atom IDs (`<source_id>-<NNN>`) are minted once and never renumbered. Semantic replacements record retirement pointers in `insights/retired.jsonl` so `get <old-id>` resolves to replacements.
- **Publish root & folder decoupling:** Resolved via `--dest-root` -> `FRAMEWERX_LIBRARY_ROOT` -> `./libraries`. Optional `publish_dir_name` decouples the live folder name from the immutable internal `slug` prefix.
- **Atomic swap & rollback:** `publish_framework.py` acquires `.publish.lock`, backs up any prior live library under `.build/<slug>/backups/<UTC>/`, swaps `.build/<slug>/staged/` into place, and immediately runs read-only post-publish smoke checks. `rollback` restores the most recent backup.

## SQLite FTS5 Schema & Retrieval
`compile_library.py` builds `insights/atoms.db` with:
- `sources` (including `channel_id`, `channel_label`), `atoms`, `retired_atoms`, `atom_links`, `reconciliations`, `patterns`, `routes`, `concepts`
- Optional visual tables: `visual_assets`, `atom_visuals`
- `atoms_fts` (BM25-weighted across title, questions, concepts, statement, mechanism, nuance, boundary, quote, and dynamic 11th `visual_context` column when visual)

`scripts/query_atoms.py`:
- Bypasses FTS5 tokenization for exact ID lookups (`get`, `related`, `evidence`) and inserts `--` safely for leading-hyphen YouTube IDs.
- Supports `--channel` filtering on `search` and `brief` and enriches reconciliation conflicts with channel `participants`.
- Normalizes symmetric UK/US spelling variants (e.g. `colour`/`color`, `centre`/`center`).
- Inspects `PRAGMA table_info(...)` dynamically so single-channel and 10-column text-only DBs remain compatible alongside multi-channel 11-column visual DBs.
- Merges generic weak tokens with optional library-local `weak_query_tokens` from `manifest.json`.
- Guards route/concept triggers with corpus IDF (`idf < 1.25` excluded from route hit counts, `cluster_strong` `>= 3` stems / `>= 8.5` IDF) and applies a scaled 45% lexical overlap floor on longer out-of-domain queries to emit `Low-confidence lexical match` warnings instead of silently returning noise.
- Falls back cleanly to `insights/atoms.jsonl` (`degraded_mode`) if SQLite FTS5 is absent on a consumer host.
