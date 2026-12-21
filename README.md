<p align="center">
  <img src="assets/banner.svg" alt="framewerx — Compile YouTube channels into offline, citation-verified decision libraries for any AI agent." width="100%">
</p>

<p align="center">
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/runtime_deps-zero-2dd4bf?style=flat-square" alt="Zero runtime dependencies"></a>
  <a href="docs/architecture.md"><img src="https://img.shields.io/badge/search-SQLite_FTS5-38bdf8?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite FTS5"></a>
  <a href="docs/agent-adapters.md"><img src="https://img.shields.io/badge/agents-AGENTS.md_%7C_Codex_%7C_Claude_%7C_Cursor-6366f1?style=flat-square" alt="Agent-agnostic"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-fbbf24?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <b>Stop dumping transcripts into a vector database.</b><br>
  <b>framewerx</b> compiles a YouTube channel or curated video list into a standalone, offline, citation-verified decision library—with verbatim quotes, explicit boundaries, conflict splits, optional SHA-256-verified visual anchors, and an agent-agnostic <code>AGENTS.md</code> + <code>scripts/query_atoms.py</code> interface.
</p>

---

### What Makes It Different

- **Zero runtime Python dependencies** — Runs on Python 3.10+ stdlib and built-in SQLite FTS5. No vector DB, no server, no API key inside generated libraries.
- **Single or multi-channel corpora** — Pass repeatable `--channel` flags or `--channels-file`, preview candidates with `discover --list-candidates`, filter searches with `--channel`, and keep cross-channel conflicts attributed rather than averaged.
- **Built for decisions, not loose snippets** — Every claim carries `kind`, `statement`, `boundary`, `mechanism`, `operator_test`, `speaker_role`, exact verbatim `quote`, and clickable timestamp URL.
- **Multimodal when video matters** — Opt-in storyboard sprite sheets, targeted keyframes, 3×3 contact sheets, optional OCR hints, and spoken-vs-screen discrepancy tracking.
- **Honest about disagreement & scope** — Splits conflicting claims instead of averaging them, flags out-of-domain queries with `Low-confidence lexical match`, and ships negative-control evaluations.
- **Agent-agnostic by design** — Root `AGENTS.md` + read-only `scripts/query_atoms.py` work with any CLI-capable agent, with generated adapters for **Codex**, **Claude Code**, and **Cursor**.

---

## See What a Verified Lookup Looks Like

Querying the bundled offline demo returns structured claims, verbatim cue spans, SHA-256-verified visual anchors, and explicit spoken-vs-screen discrepancies—with zero network access:

```json
{
  "qualified_id": "synthetic-demo:demo_01-002",
  "visual_dependency": "required",
  "visual_anchors": [
    {
      "asset_path": "corpus/visuals/demo_01/keyframes/kf_001.jpg",
      "asset_sha256": "56a7870452a9d612b2909b1a0d2fc11ff0d938d60b5c1160ead5e4774b15c7be",
      "timestamp_sec": 8.0,
      "on_screen_text": "Contrast indicator 4.8:1 PASS",
      "visual_diff_note": "Spoken script states 3.1:1 while the rendered indicator fixture records 4.8:1 PASS."
    }
  ],
  "spans": [
    {
      "quote": "Look at this screen: the contrast ratio sits at 3.1:1 in the spoken script.",
      "cue_start": 2,
      "start_sec": 5.01,
      "timestamp_url": "https://example.com/framewerx-demo/watch?v=demo_01&t=5"
    }
  ]
}
```

And asking an out-of-domain question abstains loudly instead of hallucinating a confident hit:

```json
{
  "results": [],
  "warnings": [
    "Low-confidence lexical match: no domain routes, concepts, or strong multi-term anchors matched; check library scope before citing."
  ]
}
```

---

## Try It in 30 Seconds (Offline Demo)

No YouTube network access, `yt-dlp`, or `ffmpeg` required—just Python 3.10+ with SQLite FTS5:

```bash
git clone https://github.com/sprfrkr/framewerx.git
cd framewerx

# 1. Verify Python + SQLite FTS5
python3 -m builder preflight --no-yt-dlp

# 2. Build, verify, evaluate, and publish the bundled text + visual demo
python3 examples/synthetic-library/build_demo.py

# 3. Query it offline from any directory
python3 libraries/synthetic-demo/scripts/query_atoms.py brief "batch delete dry run" --explain
python3 libraries/synthetic-demo/scripts/query_atoms.py search "contrast ratio" --json
python3 libraries/synthetic-demo/scripts/query_atoms.py get -demo_02-001 --full
python3 libraries/synthetic-demo/scripts/query_atoms.py related -demo_02-002
python3 libraries/synthetic-demo/scripts/query_atoms.py evidence demo_01-002
```

Notice `-demo_02-001` works directly without `--`—leading-hyphen YouTube video IDs are handled cleanly across `get`, `related`, and `evidence`.

---

## Why `framewerx` vs. Transcript Search / RAG Dumps

| Capability | Transcript Search / RAG Dump | `framewerx` |
|---|---|---|
| **Unit of knowledge** | Fixed-size overlapping chunks | Atomic claims (`kind`, `boundary`, `mechanism`, `operator_test`) |
| **Quote fidelity** | Fuzzy snippets or paraphrased summaries | Exact contiguous verbatim substring verified at cue/char offset |
| **Conflicting advice** | Blended or silently averaged | Explicit `reconciliation.jsonl` splits (`conditional_split`, `source_discrepancy`) |
| **Visual evidence** | Dropped (audio captions only) | Opt-in SHA-256-verified keyframes, `visual_anchors[]`, and 3×3 contact sheets |
| **Out-of-domain queries** | Confident irrelevant matches | Scaled lexical coverage floor + low-confidence warning + negative controls |
| **ID stability** | Shifting chunk IDs on re-index | Immutable `<source_id>-<NNN>` IDs + `retired.jsonl` redirects |
| **Release safety** | Mutates live index in place | Staged compile → `verify` gate → atomic publish & rollback |
| **Runtime footprint** | Vector DB + embeddings + server | One portable folder + Python stdlib + SQLite FTS5 |

---

## How the Compiler Works

```mermaid
flowchart LR
  src[YouTube / Local VTT] --> disc[Discover & Freeze]
  disc --> cap[Clean Captions + Cues]
  cap --> vis{Visual Mode}
  vis -->|opt-in| frames[Keyframes + 3x3 Sheets]
  vis -->|none| ext[Two-Pass Extraction]
  frames --> ext
  ext --> gate[Anchor & Validate]
  gate --> synth[Taxonomy + Reconciliation]
  synth --> stage[Stage Compile: FTS5]
  stage --> ver[Verify + Eval Gates]
  ver --> pub[Atomic Publish]
```

### Deterministic Python vs. Agent Judgment
`framewerx` refuses to blur deterministic engineering with LLM guesswork:

- **Deterministic Python (`framewerx` / `python3 -m builder`):** scope freezing, rolling VTT/JSON3 overlap cleanup, single-track caption fetching (HTTP 429 avoidance), SHA-256 hashing, optional keyframe extraction & 3×3 contact sheets, quote anchoring, schema/cycle validation, SQLite FTS5 compilation, adapter scaffolding, verification, evaluation, atomic publish, and rollback.
- **Agent + Reviewer Judgment:** Pass 1 exhaustive read (cue 0 → end), Pass 2 challenge pass (missed qualifiers, speaker roles, numeric epistemic status, spoken-vs-screen discrepancies), concept clustering, typed relationships, and reconciliation splits.
- **Hard stop at `awaiting_review`:** The CLI never fabricates extracts or auto-approves unreviewed files. Run `framewerx next --slug <slug>` at any time to see the exact pending stage, batch files, and copy-pasteable commands.

---

## Build a Real YouTube Channel Library

<details>
<summary><b>Expand full stage-by-stage CLI workflow</b></summary>

Install the optional console script (`pip install -e .` adds `framewerx`; `python3 -m builder` always works without installing):

```bash
# 0. Check Python FTS5, yt-dlp, and optional visual tools
framewerx preflight --visual

# 1. Preview scope against a frozen UTC timestamp (writes nothing)
framewerx init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --as-of 2026-12-18T14:56:00Z --preview

# 2. Initialize inside .build/acme-growth/, discover inventory, fetch captions
framewerx init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --as-of 2026-12-18T14:56:00Z
framewerx discover --slug acme-growth
framewerx fetch --slug acme-growth

# 3. Opt-in visual acquisition & 3x3 contact sheets (temp MP4s deleted automatically)
framewerx visuals --slug acme-growth
framewerx sheets --slug acme-growth

# 4. Prepare resumable extraction batches and check exact next step
framewerx prepare --slug acme-growth
framewerx next --slug acme-growth
```

After running two-pass extraction (`prompts/extract-pass1-pass2.md` or `prompts/extract-pass1-pass2-visual.md` + optional domain overlays under `prompts/overlays/`) and cross-source synthesis (`prompts/taxonomy-and-routing.md`, `prompts/reconciliation.md`):

```bash
framewerx anchor --slug acme-growth
framewerx validate --slug acme-growth --scope source
framewerx compile --slug acme-growth
framewerx verify --slug acme-growth --target staged
framewerx evaluate --slug acme-growth --eval-file evaluations/acme-growth-eval-candidates.json
framewerx publish --slug acme-growth --dest-root ./libraries
```

To recover from any bad release:
```bash
framewerx rollback --slug acme-growth --dest-root ./libraries
```

</details>

<details>
<summary><b>Expand generated standalone library layout</b></summary>

```text
<publish-root>/<slug>/
├── AGENTS.md                       # Primary agent-agnostic contract
├── CLAUDE.md                       # Claude Code adapter -> AGENTS.md
├── 00-START-HERE.md                # Fast entry map & query examples
├── README.md                       # Self-serve install & coverage stats
├── Insights.md                     # Provenance, caption & interpretation caveats
├── manifest.json                   # Build revision, counts, weak_query_tokens
├── scripts/
│   └── query_atoms.py              # Standalone zero-dep FTS5 + JSONL fallback CLI
├── corpus/                         # Frozen catalog, raw + clean transcripts, cue maps, optional visuals/
├── insights/                       # atoms.jsonl, atoms.db, relations, patterns, reconciliation, retired
├── taxonomy/                       # concepts.json, map.md, category/subcategory indexes
├── analysis/                       # routes.json, symptom/task routers, playbooks, intake & brief templates
├── .cursor/rules/<slug>.mdc        # Optional Cursor rule (alwaysApply: true when opened standalone)
└── cursor-rule/<slug>.mdc.template # Optional downstream rule template (alwaysApply: false)
```

</details>

---

## Agent Adapters

Every published library is **read-only** and **agent-agnostic**. Mount it anywhere and point your agent at `AGENTS.md` + `scripts/query_atoms.py`:

| Agent / Tool | Adapter Generated | Usage |
|---|---|---|
| **Any agent** | `AGENTS.md` + `scripts/query_atoms.py` | Copy the one-line setup prompt from the library's `README.md`. |
| **Codex** | `AGENTS.md` | Native contract—read directly from the library root. |
| **Claude Code** | `CLAUDE.md` | Thin pointer delegating straight to `AGENTS.md` and `query_atoms.py`. |
| **Cursor** | `.cursor/rules/<slug>.mdc` & `cursor-rule/<slug>.mdc.template` | Zero-copy multi-root attach or opt-in project rule (`alwaysApply: false`). |

---

## Requirements

| Mode | Required | Optional / Recommended |
|---|---|---|
| **Offline demo / local transcripts** | Python `3.10+` with SQLite FTS5 | GNU `timeout` (internal timeouts are always enforced) |
| **YouTube text-only builds** | Python `3.10+` (FTS5), `yt-dlp` (`>= 2026.12.12` recommended to avoid SABR/403) | GNU `timeout` |
| **Visual mode (`storyboard_*`)** | Above + `ffmpeg` / `ffprobe` (`mjpeg` + `xstack`) | `tesseract` (local OCR hints on keyframes) |

Publish root resolves in order: `--dest-root` → `FRAMEWERX_LIBRARY_ROOT` env var → `./libraries`.

---

## Documentation

| Doc | What It Covers |
|---|---|
| [`docs/quickstart.md`](docs/quickstart.md) | Synthetic demo & real YouTube channel walkthrough |
| [`docs/architecture.md`](docs/architecture.md) | Six-layer contract, immutable IDs, staging, and SQLite FTS5 schema |
| [`docs/visual-mode.md`](docs/visual-mode.md) | Opt-in visual acquisition, 3×3 contact sheets, temp-file hygiene |
| [`docs/agent-adapters.md`](docs/agent-adapters.md) | Primary `AGENTS.md` contract + Codex, Claude Code, and Cursor adapters |
| [`docs/evaluation.md`](docs/evaluation.md) | Evaluation isolation, negative controls, and release gates |
| [`RUNBOOK.md`](RUNBOOK.md) | Full operational SOP (Stages 0–10 + incremental updates) |
| [`contracts/reference-contract.md`](contracts/reference-contract.md) | Formal six-layer & consumer contract |

---

## Legal, Content Rights & License

- **License:** Builder code and templates are [MIT licensed](LICENSE) (see [NOTICE](NOTICE)).
- **Zero third-party corpora included:** This repository ships **no** third-party YouTube transcripts, downloaded video frames, or pre-built channel libraries—only tiny original synthetic fixtures (`examples/synthetic-library/` and `tests/fixtures/`).
- **Your content responsibility:** Ensure you have the rights to ingest, store, and process any channel or media you feed into `framewerx`, and comply with YouTube's Terms of Service and applicable copyright law.
- **Security:** See [SECURITY.md](SECURITY.md) — **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md).
