# framewerx Runbook

Complete repeatable Standard Operating Procedure (SOP) for creating, calibrating, verifying, documenting, publishing, and incrementally updating a standalone decision reference library under `<publish-root>/<slug>` (resolved via `--dest-root`, `FRAMEWERX_LIBRARY_ROOT`, or `./libraries`).

Always read [`Insights.md`](Insights.md) and [`contracts/reference-contract.md`](contracts/reference-contract.md) before running any stage. You can run either `framewerx <cmd>` (after `pip install -e .`) or `python3 -m builder <cmd>`. GNU `timeout` is recommended in shell automation but not required; `framewerx` enforces bounded subprocess and socket timeouts internally.

---

## Stage Boundaries: Deterministic Python vs. Agent Judgment

| Stage | Executor | Modifies | Gate |
|---|---|---|---|
| **0. Preflight & Preview** | Python (`framewerx`) | Nothing (`--preview`) | SQLite FTS5 + `yt-dlp` (+ `ffmpeg`/`ffprobe` if visual) verified |
| **1. Init & Scope Freeze** | Python (`init_framework.py`) | Work dir `.build/<slug>/` | Valid slug, explicit `--as-of` + `--days` (or curated `expected_source_ids`) |
| **2. Discover** | Python (`discover_youtube.py`) | `corpus/catalog.json`, `youtube-videos.tsv`, `source-reconciliation.md` | Exact IDs, ownership, boundary dates |
| **3. Fetch & Clean Transcripts** | Python (`fetch_transcripts.py`) | `corpus/transcripts/*`, `gaps.md`, `catalog.json` | Raw + clean hashes, `.cues.json` offsets |
| **3b. Visual Acquisition *(opt-in)*** | Python (`extract_visuals.py`, `contact_sheets.py`) | `corpus/visuals/*`, `.build/<slug>/tmp_sheets/*` | Storyboards/keyframes hashed; temp MP4s deleted; montages never published |
| **4. Prepare Batches** | Python (`prepare_extraction_batches.py`) | `.build/<slug>/batches/*.json` | Only pending/invalidated sources scheduled |
| **5. Two-Pass Extraction & Review** | **Agent + Reviewer** | `insights/extracts/<id>.json` | Stops in CLI as `awaiting_review`; requires Pass 1 + Pass 2 + review |
| **6. Anchor & Source Validation** | Python (`anchor_extract.py`, `validate_extracts.py --scope source`) | `insights/extracts/*.json`, `.build/<slug>/reports/validation.json` | Verbatim quote at span, visual SHA-256 parity, hashes, density audit |
| **7. Cross-Source Synthesis** | **Agent + Editor** | `taxonomy/concepts.json`, `insights/relations.jsonl`, `patterns.jsonl`, `reconciliation.jsonl`, `analysis/routes.json`, `playbooks/*`, `analysis/HOW-TO-RUN.md`, `analysis/intake.md`, `analysis/output-template.md`, `analysis/fixtures/*` | Non-empty reasons, acyclic `requires`/`supersedes`, split conflicts |
| **8. Stage Compile** | Python (`compile_library.py`) | `.build/<slug>/staged/` | Canonical JSONL + FTS5 DB + ID indexes + routers |
| **8b. Consumer Docs & Agent Adapters** | Python (`scaffold_framework_docs.py`) + **Editor** | `AGENTS.md`, `00-START-HERE.md`, `README.md`, `Insights.md`, `CLAUDE.md`, `.cursor/rules/<slug>.mdc`, `cursor-rule/<slug>.mdc.template` | Agent-agnostic contract complete; adapters accurate & clean |
| **9. Verify & Evaluate** | Python (`verify_framework.py`, `evaluate_reference.py`) + **Reviewer** | `.build/<slug>/reports/*` | Release gates pass (`>=90%` top-5 hits, 100% negative controls, counterfactuals, doc checks) |
| **10. Atomic Publish / Rollback** | Python (`publish_framework.py`) | `<publish-root>/<slug>` | Post-publish smoke tests pass on final path |

> **CLI Hard Stop Rule:** Running `framewerx` in a terminal never fabricates LLM extractions or auto-approves unreviewed extracts. When sources require extraction or review, the pipeline stops cleanly with status `awaiting_review` and lists exact batch files and validation commands.

---

## Stage 0 — Preflight
```bash
python3 -m builder preflight
# For visual libraries, verify ffmpeg/ffprobe (and optional tesseract):
python3 -m builder preflight --visual
```
- **Success criteria:** Confirms `python3` stdlib `sqlite3` has `FTS5` enabled, `yt-dlp` (`>= 2026.12.12`) is executable (skip with `--no-yt-dlp` for local/offline corpora), and the publish root's nearest existing parent is writable (preflight never creates directories).

## Stage 1 — Initialize Work Area & Freeze Scope
- **Preview first (no writes):**
  ```bash
  python3 -m builder init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --as-of 2026-12-18T14:56:00Z --preview
  ```
- **Initialize:**
  ```bash
  python3 -m builder init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --as-of 2026-12-18T14:56:00Z
  ```
- **Optional config flags:** `--dest-root <path>`, `--publish-dir-name <dir>` (decouple live folder name from immutable `slug`), repeatable `--channel <url>` or `--channels-file <json-or-txt>` (multi-channel libraries), `--visual-mode none|storyboard_only|storyboard_plus_keyframes`, `--visual-cues "term1,term2"`, `--weak-tokens "domain1,domain2"`, `--expected-ids-file <file>`.
- **Note:** All intermediate work, batch plans, temp media/montages, and staging builds live inside `.build/<slug>/` so `<publish-root>/<slug>` is touched **only on verified publication**.

## Stage 2 — Discover YouTube Inventory
```bash
# Optional non-destructive candidate scan across one or more channels:
python3 -m builder discover --slug acme-growth --list-candidates

# Freeze catalog.json + source-reconciliation.md:
python3 -m builder discover --slug acme-growth
```
Resolves canonical `channel_id` and label for every configured channel, enumerates `/videos` (excluding `/shorts` and `/live` unless configured), cross-checks YouTube RSS, enforces per-channel `boundary_buffer` stopping and ownership checks, deduplicates case-sensitive video IDs, records `channel_id`/`channel_label`, and logs exclusions in `corpus/source-reconciliation.md`.

## Stage 3 — Fetch & Clean Captions
```bash
python3 -m builder fetch --slug acme-growth
```
Downloads English manual subtitles first (single `--sub-langs` code to avoid HTTP 429), else English auto-captions (`json3` preferred, fallback `vtt`). Stores raw tracks in `corpus/transcripts/raw/`, writes readable Markdown (`corpus/transcripts/<id>.md`) + exact timed cue map (`corpus/transcripts/<id>.cues.json`), and hashes both raw and clean text. Genuine missing tracks vs transient failures are separated in `corpus/gaps.md`.

## Stage 3b — Visual Acquisition & Contact Sheets *(Visual Libraries Only)*
Skip when `visual_policy.mode == "none"`.
```bash
python3 -m builder visuals --slug acme-growth
python3 -m builder sheets --slug acme-growth
```
Fetches `sb0` storyboard sprite sheets and (in `storyboard_plus_keyframes`) temporarily downloads video-only `<=480p` MP4 streams into `.build/<slug>/tmp_media/`, extracts JPEG keyframes (`-q:v 4`, max width `1280px`) + optional `tesseract` OCR hints into `corpus/visuals/<id>/`, hashes assets into `visual_index.json`, and deletes temp MP4s immediately. `sheets` builds temporary 3x3 JPEG montages (`R1C1`..`R3C3`) under `.build/<slug>/tmp_sheets/`. **Never publish `tmp_sheets/` or `tmp_media/`.**

## Stage 4 — Prepare Resumable Extraction & Calibration Batches
```bash
python3 -m builder prepare --slug acme-growth --calibrate-ids <id1,id2,id3>
```
Schedules only sources whose extract is missing, failed validation, or invalidated by a changed transcript hash or prompt version. Splits very long transcripts (`> 12,000` words) at cue/topic boundaries with short overlap metadata and assigns balanced batches in `.build/<slug>/batches/`.

## Stage 5 — Two-Pass Extraction & Calibration (Agent Workflow)
1. **Calibration first:** Run Pass 1 + Pass 2 + independent review ([`prompts/extract-pass1-pass2.md`](prompts/extract-pass1-pass2.md), or [`prompts/extract-pass1-pass2-visual.md`](prompts/extract-pass1-pass2-visual.md) for visual libraries, plus any domain overlay under [`prompts/overlays/`](prompts/overlays/) and [`prompts/review-reference.md`](prompts/review-reference.md)) on 3 representative sources first.
2. **Parallel extraction:** Dispatch parallel workers writing **only** `insights/extracts/<source_id>.json`. Workers never touch `catalog.json`, `id-registry.json`, `atoms.db`, or other sources' files.
3. **Pass 1 (Exhaustive Reading):** Map cue 0 to end (plus storyboards/contact sheets and high-density keyframes when visual). Route filler/sponsors/CTAs to `rejects`.
4. **Pass 2 (Challenge Pass):** Re-read the clean transcript against the draft extract to capture omitted claims, tightened boundaries, guest vs host attribution, spoken-vs-screen discrepancies, source-local numeric tags, and section dispositions.

## Stage 6 — Anchor & Source Validation
```bash
python3 -m builder anchor --slug acme-growth
python3 -m builder validate --slug acme-growth --scope source
```
Resolves cue spans and character offsets for every verbatim `quote` / `evidence_spans[].quote`, validates visual asset SHA-256 parity, enforces [`schemas/extract.schema.json`](schemas/extract.schema.json), audits atom density on long sources, and writes `insights/extraction-log-ten-longest.md` + `reports/source-coverage.json`.

## Stage 7 — Cross-Source Synthesis (Agent + Editor)
Using [`prompts/taxonomy-and-routing.md`](prompts/taxonomy-and-routing.md) and [`prompts/reconciliation.md`](prompts/reconciliation.md):
1. Cluster active atoms into clean single primary `home` assignments and author `taxonomy/concepts.json`, `taxonomy/_category_questions.json`, and `taxonomy/_subcat_blurbs.json`.
2. Curate typed relationships in `insights/relations.jsonl` (keep `requires`/`supersedes` acyclic).
3. Curate `insights/patterns.jsonl` (deduplicating shared `evidence_group`s) and `insights/reconciliation.jsonl` (splitting colliding claims and spoken-vs-screen corrections).
4. Curate `analysis/routes.json`, `analysis/playbooks/<decision>.md`, `analysis/intake.md`, `analysis/output-template.md`, `analysis/HOW-TO-RUN.md`, and `analysis/fixtures/sample-output.md` using real minted IDs.

## Stage 8 — Compile in Staging
```bash
python3 -m builder compile --slug acme-growth
```
Copies editable docs/assets from `.build/<slug>/workspace/` into `.build/<slug>/staged/` (excluding `tmp_media/` and `tmp_sheets/`), mints/preserves immutable IDs via `insights/id-registry.json`, writes canonical JSONL files, Markdown indexes, routers, `manifest.json`, builds a fresh staged `insights/atoms.db` with FTS5 + `atom_links` (plus `visual_assets`/`atom_visuals` when visual), and invokes Stage 8b (`scaffold_docs`).

## Stage 8b — Consumer Contract, Docs & Optional Adapters
Every generated library uses `AGENTS.md` + `scripts/query_atoms.py` as its primary agent-agnostic contract, with optional adapters beside it:
- **Mandatory core:** `AGENTS.md`, `00-START-HERE.md`, `README.md`, `Insights.md`, `manifest.json`, `scripts/query_atoms.py`.
- **Optional generated adapters:** `CLAUDE.md` (delegating to `AGENTS.md`), `.cursor/rules/<slug>.mdc` (`alwaysApply: true` for standalone opens), `cursor-rule/<slug>.mdc.template` (`alwaysApply: false` for downstream projects). Codex reads `AGENTS.md` natively.

```bash
python3 -m builder scaffold --slug acme-growth
# Regenerate all template files (use only to replace stale drafts):
python3 -m builder scaffold --slug acme-growth --force-all
```
Author curated domain prose inside `.build/<slug>/workspace/` and keep `<!-- GENERATED:START --> ... <!-- GENERATED:END -->` intact so rebuilds refresh counts/revision/status cleanly.

## Stage 9 — Verify & Evaluate
```bash
python3 -m builder verify --slug acme-growth --target staged
python3 -m builder evaluate --slug acme-growth --eval-file evaluations/acme-growth-eval-candidates.json
```
Release gates require 100% deterministic integrity/doc/hygiene checks (no unresolved `{{`, no stray `tmp_media/`/`tmp_sheets/`, valid frontmatter on any present `.mdc` adapters, zero iCloud conflict files), `>= 90%` top-5 hit rate on answerable queries, and 100% negative-control abstention/warning compliance.

## Stage 10 — Atomic Publish & Rollback
```bash
python3 -m builder publish --slug acme-growth --dest-root ./libraries
```
Swaps the verified staged build into `<publish-root>/<slug>` atomically under `.publish.lock`, backs up any prior release to `.build/<slug>/backups/<timestamp>/`, and runs read-only post-publish smoke checks on the final path.

To roll back a release:
```bash
python3 -m builder rollback --slug acme-growth --dest-root ./libraries
```

## Resuming Interrupted Runs & Incremental Updates
- **Check exact next step and commands:**
  ```bash
  python3 -m builder next --slug acme-growth
  python3 -m builder status --slug acme-growth
  ```
- **Extend an existing frozen library:** Use `python3 -m builder init --slug acme-growth --update --as-of <new_utc> --days <window>` to preview additions/changes/retirements, freeze the new manifest, process only new/changed sources, re-check affected links/patterns/reconciliation/routes, compile in staging, verify, and publish.
