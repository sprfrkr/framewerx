# framewerx

**framewerx** is a zero-dependency YouTube-to-decision-library compiler. It turns a channel or curated video list into a standalone, offline, citation-verified reference library backed by SQLite FTS5, immutable atom IDs, optional visual anchors, and an agent-agnostic `AGENTS.md` + `scripts/query_atoms.py` contract.

## What every generated library provides
Each generated library implements the **Six-Layer Reference Contract** ([`contracts/reference-contract.md`](contracts/reference-contract.md)):
1. **Original Source Material** (`corpus/` — raw tracks, clean transcripts, timed cue maps, provenance, gaps, optional verified visual keyframes)
2. **Atomic Knowledge** (`insights/extracts/*.json`, `insights/atoms.jsonl`, `insights/rejects.jsonl`, `insights/retired.jsonl`)
3. **Knowledge Relationships** (`insights/relations.jsonl` — bidirectional typed graph)
4. **Cross-Source Patterns & Reconciliation** (`insights/patterns.jsonl`, `insights/reconciliation.jsonl`, `insights/reconciliation.md`)
5. **Decision Routes & Playbooks** (`analysis/routes.json`, `analysis/symptom-router.md`, `analysis/task-router.md`, `analysis/playbooks/*.md`, `taxonomy/`)
6. **Project-Specific Application** (offline queries via `scripts/query_atoms.py` or Markdown routers from Cursor, Claude Code, Codex, or any agent that reads `AGENTS.md`)

## Quick Navigation
| Need | Read |
|---|---|
| Public overview & quickstart | [`README.md`](README.md) |
| Agent rules for this builder repo | [`AGENTS.md`](AGENTS.md) |
| Builder invariants & operational caveats | [`Insights.md`](Insights.md) |
| Six-layer & consumer contract | [`contracts/reference-contract.md`](contracts/reference-contract.md) |
| Full step-by-step build & recrawl SOP | [`RUNBOOK.md`](RUNBOOK.md) |
| Extraction, overlay, taxonomy & review prompts | [`prompts/`](prompts/) |
| JSON contracts & validation schemas | [`schemas/`](schemas/) |
| Consumer documentation & adapter templates | [`templates/`](templates/) |
| Deterministic Python pipeline | [`builder/`](builder/) |
| Runnable offline synthetic demo | [`examples/synthetic-library/`](examples/synthetic-library/) |
| Isolated evaluation specs | [`evaluations/`](evaluations/) |

## Quick CLI Overview
```bash
# Check environment, SQLite FTS5, and optional CLI readiness
python3 -m builder preflight

# Preview a new YouTube library build (no writes)
python3 -m builder init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --preview

# Check status or exact next step for an in-progress build
python3 -m builder status --slug acme-growth
python3 -m builder next --slug acme-growth
```
See [`RUNBOOK.md`](RUNBOOK.md) for the complete stage-by-stage workflow.
