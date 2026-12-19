# AGENTS.md (framewerx builder)

You are working inside **framewerx**, a zero-dependency YouTube-to-decision-library compiler.

## Mandatory Startup Check
1. Read [`Insights.md`](Insights.md) and [`contracts/reference-contract.md`](contracts/reference-contract.md) before modifying builder code, prompts, schemas, or running a library build.
2. Follow [`RUNBOOK.md`](RUNBOOK.md) for all build, visual acquisition, extraction, validation, compilation, evaluation, and publication tasks.
3. Run `framewerx next --slug <slug>` (or `python3 -m builder next --slug <slug>`) to inspect exact pending stages and commands when resuming an interrupted build.

## Non-Negotiable Operational Rules
- **Zero runtime Python dependencies:** Keep `builder/` and `templates/query_atoms.py` strictly on Python 3 stdlib (`sqlite3`, `json`, `argparse`, `urllib`, `pathlib`, etc.).
- **Explicit timeouts & status logging:** Pass explicit timeouts to every subprocess and HTTP request (`run_cmd`, `--socket-timeout`, `timeout=`). Print `[stage] ...` progress lines and keep code comments concise and clear.
- **No direct data patching:** When validation, verification, or evaluation fails, fix the underlying extraction, transcript cleanup, taxonomy/routing, or builder code—never hand-edit compiled `atoms.jsonl`, `atoms.db`, `taxonomy/map.md`, or generated counts.
- **Verbatim quote fidelity:** Keep every `quote` and `evidence_spans[].quote` an exact contiguous substring of `clean_body` (`corpus/transcripts/<id>.md`). Never stitch non-contiguous text or hide visual notes inside quotes; store visual descriptions in `visual_anchors[]`.
- **Two-pass extraction & CLI hard stop:** Pass 1 maps cue 0 to end; Pass 2 re-reads the transcript against Pass 1 to capture missed qualifiers, speaker roles, numeric epistemic status, spoken-vs-screen discrepancies, and section dispositions. Never fabricate LLM extracts in deterministic CLI code.
- **Evaluation isolation:** Never copy test queries, blind paraphrases, or expected IDs from `evaluations/` into `prompts/`, `taxonomy/concepts.json`, `analysis/routes.json`, or `query_atoms.py`.
- **Temp visual hygiene:** Never publish `tmp_media/` or `tmp_sheets/` directories into a generated library. Delete temporary MP4s immediately after keyframe extraction.
- **Stage before publishing:** Always compile, validate, verify, and evaluate inside `.build/<slug>/staged/` before publishing to `--dest-root` (env `FRAMEWERX_LIBRARY_ROOT`, default `./libraries`).
- **Keep `Insights.md` current:** Record durable caveats about `yt-dlp`, caption cleanup, SQLite FTS5, `ffmpeg`/`tesseract`, or builder behavior in `Insights.md`.
