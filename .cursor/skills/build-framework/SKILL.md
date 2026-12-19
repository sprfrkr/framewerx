---
name: build-framework
description: Build, calibrate, verify, or incrementally update a standalone decision reference library from a YouTube channel or local transcript corpus using framewerx. Use whenever asked to create, build, recrawl, or update a knowledge library.
---

# Build a Standalone Reference Library with framewerx

Follow this skill alongside `AGENTS.md`, `Insights.md`, `contracts/reference-contract.md`, and `RUNBOOK.md`.

## 1. Preflight & Scope Freeze (Preview First)
Confirm:
- `slug` (e.g. `acme-growth`) and publish root (`--dest-root`, or `FRAMEWERX_LIBRARY_ROOT`, default `./libraries`)
- Source adapter (`youtube_channel` or `local_transcripts`), channel URL, tab scope (`/videos` vs `/shorts` vs `/live`), visual policy (`none` | `storyboard_only` | `storyboard_plus_keyframes`), optional overlay under `prompts/overlays/`, and frozen window (`--days N --as-of <UTC_ISO>`, `--since`/`--until`, or curated `--expected-ids-file`).

```bash
python3 -m builder preflight
python3 -m builder init --slug <slug> --channel <url> --days <N> --as-of <UTC_ISO> --preview
python3 -m builder init --slug <slug> --channel <url> --days <N> --as-of <UTC_ISO>
python3 -m builder discover --slug <slug>
python3 -m builder fetch --slug <slug>
# Opt-in visual mode only:
python3 -m builder visuals --slug <slug>
python3 -m builder sheets --slug <slug>
```

Use `python3 -m builder next --slug <slug>` at any time to inspect the exact pending stage and commands.

## 2. Calibrate on Three Representative Sources
```bash
python3 -m builder prepare --slug <slug> --calibrate-ids <id1,id2,id3>
```
Run two-pass extraction (`prompts/extract-pass1-pass2.md` or `prompts/extract-pass1-pass2-visual.md` + optional domain overlay) and review (`prompts/review-reference.md`). Run `anchor` and `validate --scope source`, then test lookups before scaling.

## 3. Parallel Extraction, Anchoring & Validation
Prepare remaining batches (`python3 -m builder prepare --slug <slug>`), run parallel workers writing only `insights/extracts/<source_id>.json`, then run:
```bash
python3 -m builder anchor --slug <slug>
python3 -m builder validate --slug <slug> --scope source
```

## 4. Synthesis, Agent-Agnostic Docs & Adapters
Follow `prompts/taxonomy-and-routing.md`, `prompts/reconciliation.md`, and `RUNBOOK.md` Stage 8b:
- Author `taxonomy/concepts.json`, `insights/relations.jsonl`, `insights/patterns.jsonl`, `insights/reconciliation.jsonl`, `analysis/routes.json`, `analysis/playbooks/*.md`, and `analysis/fixtures/sample-output.md`.
- Customize consumer docs (`AGENTS.md`, `00-START-HERE.md`, `README.md`, `Insights.md`, plus generated `CLAUDE.md` and optional `.cursor/rules/<slug>.mdc` / `cursor-rule/<slug>.mdc.template`) inside `.build/<slug>/workspace/`.

## 5. Compile, Verify, Evaluate & Publish
```bash
python3 -m builder compile --slug <slug>
python3 -m builder verify --slug <slug> --target staged
python3 -m builder evaluate --slug <slug> --eval-file evaluations/<slug>-eval-candidates.json
python3 -m builder publish --slug <slug> --dest-root <publish-root>
```
Smoke-test `<publish-root>/<slug>/scripts/query_atoms.py` from an external working directory.
