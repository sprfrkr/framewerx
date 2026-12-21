# Quickstart

## 1. Zero-Network Synthetic Demo
Verify your Python 3.10+ environment and compile the bundled text + visual demo:

```bash
python3 -m builder preflight --no-yt-dlp
python3 examples/synthetic-library/build_demo.py
```

By default this publishes to `./libraries/synthetic-demo`. Override the destination with `--dest-root` or `FRAMEWERX_LIBRARY_ROOT`:

```bash
FRAMEWERX_LIBRARY_ROOT=/tmp/my-libs python3 examples/synthetic-library/build_demo.py
```

Query from any directory:

```bash
python3 libraries/synthetic-demo/scripts/query_atoms.py brief "batch delete dry run" --explain
python3 libraries/synthetic-demo/scripts/query_atoms.py search "contrast ratio" --json
python3 libraries/synthetic-demo/scripts/query_atoms.py get -demo_02-001 --full
python3 libraries/synthetic-demo/scripts/query_atoms.py related -demo_02-002
python3 libraries/synthetic-demo/scripts/query_atoms.py evidence demo_01-002
```

## 2. Real YouTube Channel Walkthrough
Install the optional editable CLI (`pip install -e .`) or invoke `python3 -m builder` directly.

```bash
# Confirm Python FTS5, yt-dlp, and optional ffmpeg/ffprobe/tesseract
framewerx preflight --visual

# Preview scope without writing files
framewerx init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --as-of 2026-12-18T14:56:00Z --preview

# Freeze scope and acquire inventory + captions
framewerx init --slug acme-growth --channel https://www.youtube.com/@handle --days 70 --as-of 2026-12-18T14:56:00Z
framewerx discover --slug acme-growth
framewerx fetch --slug acme-growth

# Optional visual extraction + 3x3 contact sheets
framewerx visuals --slug acme-growth
framewerx sheets --slug acme-growth

# Prepare calibration or full extraction batches
framewerx prepare --slug acme-growth
framewerx next --slug acme-growth
```

### Multi-Channel, Curated Lists & Custom Domain Config
- Pass repeatable `--channel <url>` flags or `--channels-file channels.json` to combine multiple YouTube channels into one library with per-channel ownership checks, `boundary_buffer` stopping, `--channel` query filtering, and cross-channel conflict attribution.
- Run `framewerx discover --slug <slug> --list-candidates` to scan tabs non-destructively into `.build/<slug>/reports/candidates.{json,md}` before curating `expected_source_ids`.
- Use `--publish-dir-name <folder>` to decouple the published directory name from the immutable `<slug>` prefix used in citations.
- Use `--expected-ids-file ids.txt` with `window.mode == "all"` to target a curated list instead of scanning a channel's full back catalog.
- Use `--visual-cues "diagram,chart,slider"` to add domain-specific deictic terms for keyframe extraction.
- Use `--weak-tokens "startup,product"` to tune low-confidence query gating for domain-generic words.
- Add optional `series_rules` inside `.build/<slug>/config/framework.json` to classify series labels cleanly.

### Agent Extraction -> Compile -> Publish
Run Pass 1 + Pass 2 extraction (`prompts/extract-pass1-pass2.md` or `prompts/extract-pass1-pass2-visual.md` plus optional overlays in `prompts/overlays/`) and synthesis (`prompts/taxonomy-and-routing.md`, `prompts/reconciliation.md`), then finish deterministically:

```bash
framewerx anchor --slug acme-growth
framewerx validate --slug acme-growth --scope source
framewerx compile --slug acme-growth
framewerx verify --slug acme-growth --target staged
framewerx evaluate --slug acme-growth --eval-file evaluations/acme-growth-eval-candidates.json
framewerx publish --slug acme-growth --dest-root ./libraries
```
