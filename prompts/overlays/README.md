# Optional Domain Overlays

Core prompts in `prompts/` are intentionally domain-neutral so `framewerx` works on
any instructional, technical, scientific, design, or strategy YouTube corpus.

Add an overlay here when a corpus benefits from domain-specific extraction guidance,
then reference it in your build instructions or extraction worker prompt alongside
`prompts/extract-pass1-pass2.md` or `prompts/extract-pass1-pass2-visual.md`.

Included example overlays:
- [`visual-design.md`](visual-design.md) — Guidance for UI/graphic design, typography, layout, and critique channels.
- [`startup-strategy.md`](startup-strategy.md) — Guidance for entrepreneurship, growth, pricing, and marketplace strategy channels.

Pair overlays with matching `framework.json` configuration:
- `visual_policy.cue_terms`: domain terms that should trigger extra keyframe extraction.
- `facet_keys`: domain applicability facets (e.g., `["stage", "business_model"]` or `["medium", "viewport"]`).
- `weak_query_tokens`: hyper-frequent domain nouns that should not trigger route/concept hits alone.
