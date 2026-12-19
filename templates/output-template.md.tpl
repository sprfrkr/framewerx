# Decision Brief (`{{SLUG}}`)

> For a simple lookup/definition request, omit diagnostic sections and return only the definition, contrast, example (if supported), and citations.

## Decision and priority
State the decision on the table, the recommended next step (which may be "measure first" or "do not change yet"), and why it precedes alternatives.

## Workspace evidence
List each decisive fact with its workspace source (file path, artifact, or observed measurement with window). Explicitly separate **Implemented**, **Measured**, **Assumed**, and **Missing**.

## Source evidence
For each surviving recommendation, list `{{SLUG}}:<atom-id>` (plus any sibling libraries by namespace), exact relevant boundary/conditions, mechanism, timestamped source URL, and clearly label any `[Editorial Synthesis]`.

## Comparison & Blocked by boundary
- **Strongest alternative:** Option, winning conditions, and unresolved conflicts (`insights/reconciliation.md`).
- **Blocked by boundary:** `<slug>:<atom-id>` | Failed condition/boundary | Workspace fact that failed it (atom or sub-exception was NOT applied).

## Application
Smallest useful next action, affected state/artifact, ordered steps, exit/suppression rules, and acceptance criteria. Separate proposed design from authorized edits.

## Verification
Observable outcome, scope/denominator/time window, guardrail, and explicit **Falsifier** (what observation reverses this recommendation). If no baseline exists, specify what to measure first.

## Trace
Library slug, `manifest.json` `build_revision`, snapshot window, and cited IDs.
