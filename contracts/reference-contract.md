# Reference Library Contract (v1.0.0)

This contract defines what every generated library built by **framewerx** (`<publish-root>/<slug>`) MUST provide to consuming projects and AI coding agents.

---

## 1. Six Knowledge Layers & Traceability

Every generated library provides six complementary, strictly traceable views of the same evidence. No layer may invent facts absent from Layer 1 unless explicitly labeled as editorial synthesis or project-local application.

| Layer | Purpose | Canonical Artifacts | Question Answered |
|---|---|---|---|
| **1. Original Source Material** | Offline, time-anchored, verifiable raw evidence (+ optional verified visual keyframes) | `corpus/catalog.json`, `corpus/transcripts/raw/*`, `corpus/transcripts/<id>.md`, `corpus/transcripts/<id>.cues.json`, `corpus/source-reconciliation.md`, `corpus/gaps.md`, optional `corpus/visuals/*` | *What was actually said or shown, by whom, when, and with what caption reliability?* |
| **2. Atomic Knowledge** | Self-contained, decision-changing claims | `insights/extracts/<source_id>.json`, `insights/atoms.jsonl`, `insights/rejects.jsonl`, `insights/retired.jsonl` | *What decision does this change, why does it work, where does it break, and how do we test it?* |
| **3. Knowledge Relationships** | Typed, bidirectional knowledge graph | `insights/relations.jsonl` + `atom_links` in `insights/atoms.db` | *What implements, requires, measures, qualifies, contrasts, supports, exemplifies, or supersedes this claim?* |
| **4. Cross-Source Patterns & Reconciliation** | Recurring mechanisms & explicit disagreement splits | `insights/patterns.jsonl`, `insights/reconciliation.jsonl`, `insights/reconciliation.md` | *Where do sources reinforce each other, share the same case study, or conflict under different conditions?* |
| **5. Decision Routes & Playbooks** | Work- and symptom-oriented entry points & sequences | `analysis/routes.json`, `analysis/symptom-router.md`, `analysis/task-router.md`, `analysis/playbooks/*.md`, `taxonomy/concepts.json`, `taxonomy/` | *Where do I enter from a problem or task without knowing source jargon?* |
| **6. Project-Specific Application** | Consuming-project briefs, edits, and verification checks | Generated *only inside the consuming project* using `analysis/output-template.md` | *Given this project's real artifacts and measurements, what should we do next, what is blocked, and what falsifies it?* |

### Traceability Invariants
1. **Top-down & bottom-up traversal:** From any playbook step or route -> active atom ID -> typed neighbors (`implements`, `requires`, `measures`, `qualifies`, `contrasts`, `supersedes`) -> exact quote + cue span + clickable timestamp URL (plus verified JPEG `asset_path` when `visual_dependency: "required"`).
2. **Evidence isolation:** Consumer projects never mutate `corpus/`, `insights/`, `taxonomy/`, `analysis/`, or `atoms.db`.
3. **No silent synthesis promotion:** Playbooks and patterns link back to underlying atom IDs and are never counted as independent empirical votes or replacements for primary atoms.
4. **Distinguish shared anecdotes from independent proof:** Repeated mentions of the same case or reused demo across videos share an `evidence_group` identifier.

---

## 2. Four Supported Downstream Request Types

The primary agent-agnostic contract (`AGENTS.md`) and optional adapters (`CLAUDE.md`, `.cursor/rules/<slug>.mdc`, `cursor-rule/<slug>.mdc.template`, `analysis/HOW-TO-RUN.md`) support four request patterns using proportional effort:

1. **Look up or explain**
   - *User intent:* "What does `<term/concept>` mean, and what is commonly mistaken for it?"
   - *Required response:* Concise definition, nearest contrasting concept (via `taxonomy/concepts.json` and `contrasts` links), one grounded example if present, and `<slug>:<atom-id>` + timestamped citation. Does NOT require a full intake questionnaire.
2. **Diagnose or decide**
   - *User intent:* "Why is `<symptom>` happening in our project, and what should we do first?"
   - *Required response:* Minimal targeted intake from workspace/user, competing explanations, distinguishing evidence needed, strongest applicable recommendation, explicit `Blocked by boundary` list, and falsifier.
3. **Design or implement**
   - *User intent:* "Use this library to design or modify `<artifact/feature/flow>`."
   - *Required response:* Ordered sequence, prerequisites, constraints, verification criteria, exclusions, and acceptance checks grounded in verified workspace paths.
4. **Audit or challenge**
   - *User intent:* "What is wrong with our current `<proposal/spec/design/metric>`?"
   - *Required response:* Supporting AND opposing evidence from the library (checking `contrasts`, `qualifies`, `reconciliation.jsonl`), hidden assumptions required for the proposal to hold, failure modes, and the smallest disconfirming test.

---

## 3. Consumer Procedure & Decision Brief Format

### Consumer 7-Step Procedure
1. **Intake:** Start from the actual question and requested deliverable. Read the consuming project's real files/artifacts first. Record observed vs. inferred vs. stale vs. missing facts. Ask only for facts that materially change a branch. Missing measurement != measured zero.
2. **Route:** Pick 1 primary route and up to 2 related routes in `analysis/routes.json` (or `symptom-router.md` / `task-router.md`), AND cross-check via `scripts/query_atoms.py search` or `brief` across all taxonomy homes so a misplaced or multi-topic claim is never missed. Deduplicate IDs. Treat `Low-confidence lexical match` warnings as scope signals.
3. **Inspect:** Read compact decision fields first (`get`, `brief`), then pull `related <id>` (bidirectional) and `evidence <id>` + `reconciliation` before relying on any consequential claim. For visual libraries, inspect cited JPEG `asset_path` files whenever `visual_dependency` is `"required"`. Use raw transcripts only for targeted passage verification.
4. **Apply boundary checks:** Classify every material candidate as `applies`, `blocked`, `needs evidence`, or `outside scope` against workspace facts. Unknown is neither match nor mismatch. If only a sub-exception fails, block that exception without discarding valid parts of the atom.
5. **Synthesize:** Compare the strongest plausible alternative. Keep source claims, editorial synthesis, verified workspace facts, and project-specific proposals strictly separated. Never invent numerical benchmarks or percentages.
6. **Cite:** Every substantive recommendation cites `<slug>:<atom-id>`, triggering workspace fact/file, applicable boundary, falsifier, and for decisive claims a timestamped URL + library revision.
7. **Respect scope:** Answer questions in chat; edit project files or write briefs in the consuming project only when asked; never write project data into `<publish-root>/<slug>`.

### Consequential Decision Brief (`analysis/output-template.md`)
For diagnoses, implementation plans, and audits, emit these sections (omitting only sections irrelevant to a simple lookup):
1. **Decision and priority** — The choice, recommended next step (which may legitimately be "measure first" or "do not change yet"), and why it precedes alternatives.
2. **Workspace evidence** — Decisive facts and exact workspace file/measurement sources; explicitly split *implemented behavior*, *observed/measured behavior*, *assumptions*, and *missing facts*.
3. **Source evidence** — Namespaced `<slug>:<atom-id>`, exact conditions, mechanism, timestamped source URL (or native locator for non-video libraries), and clear markers for editorial synthesis.
4. **Comparison & Blocked by boundary** — Strongest competing alternative + winning conditions + unresolved conflicts; plus each excluded atom or sub-exception under `Blocked by boundary` with the exact failed condition.
5. **Application** — Smallest useful next action, affected state/artifact, ordered sequence, constraints, and acceptance criteria.
6. **Verification** — Observable outcome, scope/denominator/window, guardrail, and falsifier (stating what to measure if baseline is absent).
7. **Trace** — Library slug, `manifest.json` build revision, snapshot date, and cited IDs.

---

## 4. Multi-Library Composition & Isolation Contract

When a consuming project mounts multiple libraries (e.g., `acme-growth`, `design-craft`, `sibling-library`):
- **Namespace every citation:** `acme-growth:<id>`, `design-craft:<id>`, `sibling-library:<id>`.
- **Domain routing without priority bias:** Consult each library for the question its evidence governs. When two libraries conflict, adjudicate by matching each library's explicit boundary conditions against workspace facts; report unresolved tensions directly rather than imposing a fixed library ranking.
- **Root resolution:** Generated libraries resolve paths relative to the directory containing their own `manifest.json` / `00-START-HERE.md` / `scripts/query_atoms.py`, never assuming the first `Insights.md` in a multi-root workspace belongs to them.
- **Legacy compatibility:** Do not assume pre-builder libraries without `atoms.db` or `manifest.json` support SQLite; fall back to native Markdown routers and exact JSONL ID lookups.
- **Isolation:** Running a library against two different projects must produce branch-specific outputs with zero writes inside `<publish-root>/<slug>`.

---

## 5. Minimum Atom & Relationship Schema Contract

- **Allowed `kind`:** `insight`, `tactic`, `diagnostic`, `anti-pattern`, `definition`, `metric`, `framework`.
- **Allowed `status`:** `active`, `retired`, `superseded`.
- **Allowed `evidence_type`:** `recommendation`, `anecdote`, `reported_measurement`, `illustration`, `forecast`, `definition`, `framework_structure`.
- **Allowed `speaker_role`:** `host`, `guest`, `attributed_quote`, `challenged_view`, `unknown`.
- **Allowed `relation` (`insights/relations.jsonl`):** `implements`, `requires`, `measures`, `qualifies`, `contrasts`, `supports`, `example_of`, `supersedes`.
  - Bidirectional indexing is derived automatically by the compiler from one canonical recorded edge.
  - `requires` and `supersedes` graphs must be acyclic.
- **Immutable IDs:** `<source_id>-<NNN>` minted once and stored in `insights/id-registry.json`. Adding a missed claim appends the next unused sequence number and never renumbers existing IDs. Material semantic splits/merges mint new IDs and record `retired`/`superseded` pointers so `get <old-id>` resolves cleanly with replacement links.
