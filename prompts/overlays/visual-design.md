# Domain Overlay: Visual & Design Craft

Use alongside `prompts/extract-pass1-pass2-visual.md` for visual design, UI/UX, typography, color theory, layout, and critique corpora.

- **Suggested `visual_policy.cue_terms`:** `["margin", "gutter", "column", "baseline", "grid", "kerning", "tracking", "leading", "hierarchy", "white space", "gradient", "contrast", "palette", "hex", "swatch"]`
- **Suggested `facet_keys`:** `["medium", "viewport", "asset_type"]`
- **Visual details to capture in `on_screen_text`:**
  - Exact hex codes, contrast ratios, opacity/blend modes, font names, sizes, weights, and leading ratios (cross-checking OCR against the full-res keyframe).
  - Grid math (canvas dimensions, outer margins, gutters, column counts, span widths).
  - Before/after alignment, spacing, and focal-point deltas inside `visual_diff_note`.
- **Media constraints:** Populate `media_constraints[]` (e.g. `["print_poster"]`, `["mobile_ui"]`, `["packaging"]`, `["vector_mark"]`).
- **Software-tool hygiene:** Extract app UI clicks only when they demonstrate a transferable design principle; otherwise send pure hotkey sequences to `rejects[]`.
- **Spelling consistency:** Normalize queries naturally (the built-in query script handles UK/US spelling variants such as `colour`/`color` and `centre`/`center`).
