# {{HEADER_TITLE}} (`{{SLUG}}`)

{{DOMAIN_DESCRIPTION}}

## Enable This Library in Any Project (Agent-Agnostic First)

The primary contract for this standalone library is [`AGENTS.md`](AGENTS.md) + read-only CLI [`scripts/query_atoms.py`](scripts/query_atoms.py) (Python 3 stdlib only). It works with **Codex, Claude Code, Cursor, or any CLI-capable AI coding agent**.

### 1. Generic Prompt (Works with Any Agent)
Copy this prompt into your target project:
```text
Read {{DEFAULT_LIBRARY_PATH}}/AGENTS.md and {{DEFAULT_LIBRARY_PATH}}/Insights.md, then use python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" brief "<your question>" --limit 5 --explain --json (read-only) when answering questions about {{DOMAIN_SCOPE_FRAGMENT}}. Cite {{SLUG}}:<atom-id> and never modify {{DEFAULT_LIBRARY_PATH}}.
```

### 2. Optional Editor / Agent Adapters
- **Codex:** Attach or reference this folder; root `AGENTS.md` is already Codex's native contract.
- **Claude Code:** Point your project's `CLAUDE.md` at `{{DEFAULT_LIBRARY_PATH}}/CLAUDE.md` (which delegates directly to `AGENTS.md` and `scripts/query_atoms.py`).
- **Cursor (auto-attach, recommended `alwaysApply: false`):**
  ```text
  Read {{DEFAULT_LIBRARY_PATH}}/README.md and enable the {{SLUG}} framework as a Cursor rule in this project.
  ```
- **Cursor (always-on `alwaysApply: true`):** Use only when the consuming repo is dedicated to this domain and `{{DEFAULT_LIBRARY_PATH}}` is **not** attached as a separate workspace root:
  ```text
  Read {{DEFAULT_LIBRARY_PATH}}/README.md and enable the {{SLUG}} framework as an always-on Cursor rule (alwaysApply: true) in this project.
  ```
- **Cursor multi-root workspace (zero-copy):** Run `File -> Add Folder to Workspace...` and select `{{DEFAULT_LIBRARY_PATH}}`. Its built-in `.cursor/rules/{{SLUG}}.mdc` loads automatically.

### Agent Setup Instructions (Follow When Asked to Enable `{{SLUG}}`)

If a user asks you to enable or add `{{SLUG}}` to their project from this README:

1. **Confirm target vs. library boundary:** Install rules or references inside the **consuming project repository**. Never edit, write project notes into, or copy project files into `{{DEFAULT_LIBRARY_PATH}}`.
2. **Check workspace / adapter overlap:**
   - For **Cursor**, check whether `{{DEFAULT_LIBRARY_PATH}}` is already attached as a folder in the current workspace. If it is, its built-in `.cursor/rules/{{SLUG}}.mdc` already loads automatically (`alwaysApply: true`); do **not** create a duplicate `alwaysApply: true` rule inside the consuming project.
   - For **Claude Code / Codex / generic agents**, add a short read-only reference line in the consuming project's `AGENTS.md` or `CLAUDE.md` pointing to `{{DEFAULT_LIBRARY_PATH}}/AGENTS.md` and `scripts/query_atoms.py`.
3. **If creating `<project>/.cursor/rules/{{SLUG}}.mdc`:**
   - Ensure `<project>/.cursor/rules/` exists.
   - Read `{{DEFAULT_LIBRARY_PATH}}/cursor-rule/{{SLUG}}.mdc.template` and write its contents to `<project>/.cursor/rules/{{SLUG}}.mdc`.
   - Keep `alwaysApply: false` by default (domain-scoped via `description`), OR switch to `alwaysApply: true` only when explicitly requested AND `{{DEFAULT_LIBRARY_PATH}}` is not mounted as a workspace root.
   - Preserve any sibling library rules already present in `.cursor/rules/` (or `AGENTS.md`/`CLAUDE.md`) as separate entries; never overwrite them or invent a cross-library priority order.
4. **Verify read-only CLI lookup from `<project>`:**
   ```bash
   python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" search "{{SAMPLE_QUERY}}" --limit 1 --json
   ```
   Confirm `"slug": "{{SLUG}}"` and `"retrieval_mode": "sqlite_fts5"` (or note `"degraded_jsonl"` fallback if host SQLite lacks FTS5).
5. **Confirm completion:** Report the created/updated file path, active adapter mode, smoke-test result, and that `{{DEFAULT_LIBRARY_PATH}}` remains strictly read-only.

## Quick Entry Files

| Purpose | File |
|---|---|
| Library overview & CLI quickstart | `00-START-HERE.md` |
| Primary agent-agnostic contract & limits | `AGENTS.md` |
| Claude Code adapter | `CLAUDE.md` |
| Cursor adapters | `.cursor/rules/{{SLUG}}.mdc`, `cursor-rule/{{SLUG}}.mdc.template` |
| Source provenance, caveats & interpretation invariants | `Insights.md` |
| Step-by-step usage for lookups, diagnoses, briefs & audits | `analysis/HOW-TO-RUN.md` |
| Symptom-driven / task-driven entry routers | `analysis/symptom-router.md`, `analysis/task-router.md` |
| Intake & structured output templates | `analysis/intake.md`, `analysis/output-template.md` |

## Agent CLI Quick Reference
Run read-only from any directory (`scripts/query_atoms.py` requires only Python 3 stdlib; leading-hyphen YouTube IDs work directly without `--`):
```bash
python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" brief "<question>" --limit 5 --explain --json
python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" search "{{SAMPLE_QUERY}}" --limit 5 --json
python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" get <atom-id> --full --json
python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" related <atom-id> --json
python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" evidence <atom-id> --context-cues 2 --json
python3 "{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py" home "<category>/<subcat>" --limit 20 --json
```
{{VISUAL_EVIDENCE_SECTION}}
<!-- GENERATED:START -->
- **Ingest / Freeze UTC:** `{{FROZEN_AT_UTC}}`
- **Build revision:** `{{BUILD_REVISION}}` (`{{RELEASE_STATUS}}`)
- **Window:** `{{WINDOW_DESC}}`

## Provenance & Coverage Counts
| Metric | Count |
|---|---:|
| Sources discovered | {{SOURCES_DISCOVERED}} |
| Sources eligible | {{SOURCES_ELIGIBLE}} |
| Sources fetched (full) | {{SOURCES_FETCHED}} |
| Sources partial | {{SOURCES_PARTIAL}} |
| Sources gap | {{SOURCES_GAP}} |
| Sources extracted | {{SOURCES_EXTRACTED}} |
| Sources reviewed | {{SOURCES_REVIEWED}} |
| Sources published | {{SOURCES_PUBLISHED}} |
| Active atoms | {{ATOMS_ACTIVE}} |
| Retired / superseded atoms | {{ATOMS_RETIRED}} |
| Rejected non-claims | {{REJECTS}} |
| Typed relations | {{RELATIONS}} |
| Cross-source patterns | {{PATTERNS}} |
| Reconciliation entries | {{RECONCILIATIONS}} |
| Decision routes | {{ROUTES}} |
| Playbooks | {{PLAYBOOKS}} |{{VISUAL_STATS_ROWS}}
{{CHANNELS_SECTION}}
## Breakdown by Kind & Primary Home
{{BREAKDOWN_MARKDOWN}}
<!-- GENERATED:END -->

## Limitations & Provenance Notes
- Check `corpus/source-reconciliation.md` for excluded items and date-boundary checks.
- Check `corpus/gaps.md` for any uncaptioned or partial sources.
- Check `insights/reconciliation.md` for conflicting claims and source-correction splits (do not average split claims).
- Check `Insights.md` for caption provenance, source-local numeric discipline, and consumer invariants.
- This folder is read-only to consuming projects; never write project data, notes, or edits inside this directory.
