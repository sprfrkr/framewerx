# Visual Mode & Contact Sheets

Visual acquisition is strictly **opt-in** via `visual_policy.mode` in `framework.json`:

| Mode | Downloads Video? | Artifacts Saved in `corpus/visuals/<id>/` |
|---|---|---|
| `none` *(default)* | No | None (zero media overhead) |
| `storyboard_only` | No (`sb0` sprite sheets only) | `storyboard/sheet_XX.jpg` + `storyboard_index.json` |
| `storyboard_plus_keyframes` | Temporary video-only MP4 (`<=480p`/`720p`) | Storyboards + JPEG keyframes (`-q:v 4`, max `1280px`) + optional `tesseract` OCR hints + `visual_index.json` |

## Commands
```bash
framewerx visuals --slug <slug>
framewerx sheets --slug <slug>
```

## Key Design Safeguards
- **Temporary media deleted automatically:** Downloaded video-only MP4 files live under `.build/<slug>/tmp_media/` and are removed in a `finally` block right after keyframe extraction.
- **3x3 contact sheets cut multimodal read load ~9x:** `framewerx sheets` uses `ffmpeg xstack` to pack extracted keyframes into temporary 3x3 JPEG montages (`R1C1`..`R3C3`) under `.build/<slug>/tmp_sheets/` alongside `sheets_index.json`. Agents scan montages first and open full-res keyframes only where small text or exact settings matter.
- **Never published:** `compile_library.py` ignores `tmp_media/` and `tmp_sheets/`, and `verify_framework.py` fails if either folder appears inside a staged or published library.
- **Spoken-vs-screen integrity:** Transcript quotes (`quote` / `evidence_spans[].quote`) remain 100% verbatim substrings of the caption transcript. Visual meaning, OCR values, and discrepancies (e.g. a narrator reading one number while the UI shows another) belong in `visual_anchors[]` (`observed_on_screen`, `on_screen_text`, `visual_diff_note`) and `insights/reconciliation.jsonl`.
- **SHA-256 verification:** `anchor_extract.py` hashes every referenced JPEG asset; `compile_library.py` populates `visual_assets` and `atom_visuals`; `verify_framework.py` confirms parity between JSONL and SQLite.
- **Audited talking-head exemptions (`visual_audit_note`):** When a quote matches a deictic cue purely from spoken idiom and inspecting keyframes confirms no diagram, slide, or UI artifact is shown, record a `visual_audit_note` (`>= 20` characters) naming the inspected frames instead of fabricating a `visual_anchor`. `validate_extracts.py` suppresses the warning only when that note is present.

## Domain-Neutral Cue Core + Optional Overlays
`extract_visuals.py` detects frames using chapters, scene changes, and a domain-neutral deictic cue core (`look at`, `on screen`, `this version`, `before and after`, etc.). Pass `--visual-cues "term1,term2"` on `init` or set `visual_policy.cue_terms` in `framework.json` to include domain terms, and pair with optional overlays under `prompts/overlays/` (for example `visual-design.md`).
