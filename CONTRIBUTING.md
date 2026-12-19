# Contributing to framewerx

Thanks for helping improve `framewerx`.

## Design Principles
1. **Zero runtime Python dependencies:** Keep `builder/` and `templates/query_atoms.py` strictly on Python 3.10+ stdlib.
2. **No third-party corpora or private paths:** Never commit YouTube transcripts, downloaded frames, personal filesystem paths, or pre-built third-party libraries. Use small original synthetic fixtures under `tests/fixtures/` or `examples/`.
3. **Deterministic CLI, honest human/agent boundary:** Never add fake LLM output generators or auto-approve unreviewed extracts in `builder/`.
4. **Explicit timeouts and progress logs:** Pass explicit timeouts to every subprocess and HTTP call, and log `[stage] ...` progress lines.
5. **Evaluation isolation:** Never copy evaluation questions or expected IDs into `prompts/`, `taxonomy/concepts.json`, `analysis/routes.json`, or query ranking heuristics.

## Local Checks Before Opening a PR
```bash
python3 -m unittest discover -s tests
python3 -m builder preflight --no-yt-dlp
python3 examples/synthetic-library/build_demo.py --staged-only
```

If you change extraction rules, caption cleanup, or SQLite FTS5 indexing, add a targeted regression test under `tests/` and update `Insights.md` if the change reflects a durable operational invariant.
