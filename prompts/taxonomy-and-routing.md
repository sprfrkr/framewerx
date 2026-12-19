# Taxonomy, Concept Glossary & Decision Routing Prompt (v1.0.0)

Use this rubric during cross-source synthesis (Stage 7) **after** all source extracts pass validation.

## Strict Separation Rule
**Never look at `evaluations/` when building `taxonomy/concepts.json`, `analysis/routes.json`, or `analysis/playbooks/`.** Build discovery language solely from reviewed extracts and ordinary product engineering / founder vocabulary.

---

## 1. Emergent Primary Taxonomy (`taxonomy/`)
1. Cluster active atoms by the **real product decision they resolve**, not by video title or episode number.
2. Assign every active atom **exactly one primary `home`** (`<category>/<subcategory>`).
3. Keep each subcategory focused and bounded (`~5–45` atoms ideally; split any bucket exceeding ~60 atoms into distinct decision subcategories). **Zero oversized `misc/general` catch-all buckets.**
4. Write every `<category>/README.md` around the concrete decision question the category answers (e.g., *"Which numbers prove value vs. mask decay?"*).
5. Keep `taxonomy/<category>/<subcategory>/index.md` and `taxonomy/map.md` **ID-only** (generated deterministically by `compile_library.py`).

## 2. Search Terminology & Aliases (`taxonomy/concepts.json`)
Map ordinary product language and commonly confused concepts to canonical terms and anchor atoms:
- Include **aliases** (e.g., *"chicken and egg problem"* -> `cold_start`, *"AHA moment"* -> `first_value` / `activation`).
- Include **symptom_phrases** (e.g., *"signups doubled from a promo but nobody sticks"*, *"competitor copied all our features"*).
- Include **confused_with** pairs so lookup requests immediately warn against conflation (e.g., *viral loop* vs. *network effect*; *vanity signup growth* vs. *product-market fit*; *shipping speed* vs. *learning velocity*).

## 3. Typed Cross-Atom Relationships (`insights/relations.jsonl`)
Maintain one canonical directional edge per relationship (the compiler builds bidirectional lookup automatically):
- `implements` (tactic -> insight/framework)
- `requires` (claim -> prerequisite condition/instrumentation; MUST be acyclic)
- `measures` (metric/diagnostic -> insight/outcome)
- `qualifies` (caveat/exception -> rule it narrows)
- `contrasts` (claim <-> opposing/alternative claim)
- `supports` (case/example -> principle)
- `example_of` (anecdote/case -> principle or framework)
- `supersedes` (newer/corrected claim -> retired claim; MUST be acyclic)

Every curated link MUST include a concise `reason` explaining *why* a reader inspecting one atom needs the neighbor.

## 4. Multi-Entry Decision Routes (`analysis/routes.json`)
Create both:
- **`symptom_routes`:** Starting from an observable problem in a product (*"Signups stall before first useful result"*, *"Users invite teammates who never return"*).
- **`task_routes`:** Starting from engineering/product work (*"Designing profile & onboarding flow"*, *"Selecting activation & retention metrics"*, *"Evaluating fundraising readiness"*).

Each route defines:
- `example_questions`: Ordinary product phrasing (not copied evaluation prompts)
- `required_facts`: Minimal workspace/telemetry facts needed before applying advice
- `first_read_ids`: 3–7 highest-leverage distinct atom IDs (never 50 IDs)
- `homes`: 1–3 relevant taxonomy homes
- `playbook`: Path to `analysis/playbooks/<id>.md` if promoted, else `null`
- `alternatives` & `related_routes`: Cross-route jumps for multi-topic symptoms

## 5. Evidence-Backed Playbooks (`analysis/playbooks/<decision>.md`)
Promote a route to a playbook **only when reviewed atoms support a genuine branching sequence** (prerequisite checks -> branching condition -> ordered actions -> exclusions -> measurement -> citations).
- Clearly label editorial synthesis (`[Editorial Synthesis]`) vs. cited source atoms (`<slug>:<id>`).
- Never invent numerical targets inside a playbook; cite exact atom thresholds with their `epistemic_status` or state what baseline to measure first.
