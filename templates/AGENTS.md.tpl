# Agents ({{SLUG}})

This directory is a standalone, evidence-verified reference library for **{{TITLE}}**.
Identify this root by the directory containing this file and `manifest.json` (slug: `{{SLUG}}`). Resolve all paths relative to this root—never assume the first `Insights.md` or `00-START-HERE.md` in a multi-root workspace belongs to `{{SLUG}}`.

This `AGENTS.md` file is the **primary agent-agnostic contract** (Codex-native, referenced by `CLAUDE.md` for Claude Code and by `.cursor/rules/{{SLUG}}.mdc` / `cursor-rule/{{SLUG}}.mdc.template` for Cursor).

## When to Use It
{{WHEN_TO_USE}}

Do NOT inject `{{SLUG}}` guidance into unrelated coding, infrastructure, or out-of-domain tasks unless the user asks for `{{SLUG}}` guidance or the work directly touches the domain above.

## Supported Request Types
1. **Look up or explain** — Definition, nearest contrasting term (`taxonomy/concepts.json`), one grounded example if present, and `{{SLUG}}:<atom-id>` + timestamped locator. No long intake required.
2. **Diagnose or decide** — Targeted workspace/artifact intake, competing hypotheses, distinguishing checks, strongest applicable recommendation, `Blocked by boundary`, and falsifier.
3. **Design or implement** — Ordered steps, prerequisites, constraints, edge cases, and concrete verification/acceptance tests grounded in the consuming project's real artifacts.
4. **Audit or challenge** — Supporting AND opposing evidence (`contrasts`, `reconciliation`), hidden assumptions, failure modes, and smallest disconfirming check.

## Consumer Procedure (7 Steps)
1. **Intake:** Start from the user's actual question. Inspect the consuming project's actual artifacts (files, assets, comps, code, docs, or data) first. Separate *observed*, *implemented*, *inferred*, *stale*, and *missing* facts (missing evidence is NOT zero). Ask only for facts that materially change a branch.
2. **Route:** Query via `scripts/query_atoms.py brief "<question>" --limit 5 --explain --json` (or pick 1 primary + up to 2 related routes in `analysis/routes.json` / routers AND cross-search across all homes). Deduplicate IDs. Note: if a `Low-confidence lexical match` warning appears, disclose that the question may be outside library scope instead of forcing citations.
3. **Inspect:** Read compact decision fields (`get`/`brief`), then inspect `related <id>` (both directions) and `evidence <id>` + `insights/reconciliation.md` before relying on any consequential claim.
{{VISUAL_FAST_STEP}}4. **Boundary check:** Classify each candidate as `applies`, `blocked`, `needs evidence`, or `outside scope`. Unknown is neither match nor mismatch. If only a sub-exception fails, block that exception specifically.
5. **Synthesize:** Compare the strongest plausible alternative. Keep source claims, editorial synthesis, verified workspace facts, and project-specific proposals separated. Never invent numerical targets, ratios, or measured lift estimates.
6. **Cite:** Cite `{{SLUG}}:<atom-id>`, triggering workspace fact/artifact, boundary, falsifier, and timestamped source link (plus library `build_revision` in saved briefs).
7. **Respect scope:** Answer questions in chat; only write briefs or edit files in the consuming project when asked. Never edit files inside `{{SLUG}}`.

## Multi-Library Composition
When combined with other standalone libraries (for example a sibling library `other-domain`), use each for its own domain, cite by namespace (`{{SLUG}}:<id>`, `other-domain:<id>`), never assume older libraries contain SQLite, and resolve cross-library tensions against actual workspace facts without inventing a fixed priority hierarchy.

## Limits
- Never load the full `insights/atoms.jsonl`, `taxonomy/map.md`, or `corpus/transcripts/` into context unless verifying a specific passage.
{{VISUAL_LIMIT_BULLET}}- A pattern or playbook links back to underlying atoms and never counts as independent empirical proof.
- Do not edit atoms, quotes, taxonomy, or `atoms.db` to match a consuming project.
