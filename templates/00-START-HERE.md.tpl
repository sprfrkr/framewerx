# {{HEADER_TITLE}}

{{DOMAIN_DESCRIPTION}}

<!-- GENERATED:START -->
- **Library slug:** `{{SLUG}}`
- **Build revision:** `{{BUILD_REVISION}}`
- **Release status:** `{{RELEASE_STATUS}}`
- **Snapshot window:** `{{SNAPSHOT_SUMMARY}}`
- **Active atoms:** `{{ATOMS_ACTIVE}}` across `{{SOURCES_REVIEWED}}` reviewed sources (`{{SOURCES_GAP}}` gaps)
- **Storage:** Canonical `insights/atoms.jsonl` + rebuildable SQLite FTS5 index `insights/atoms.db` + ID-only `taxonomy/`{{VISUAL_STORAGE_NOTE}}
<!-- GENERATED:END -->

## What this library can and cannot answer
- **Answers well:** Decisions, mechanisms, diagnostic questions, trade-offs, prerequisites, anti-patterns, and cited patterns grounded directly in `{{TITLE}}` sources.
- **Cannot answer:** Unobserved facts or data from your workspace, invented numeric targets/percentages, or topics outside the frozen snapshot (`corpus/gaps.md` and `corpus/source-reconciliation.md`).

## Fastest lookup paths
From any terminal or consuming project (read-only, zero dependencies beyond Python 3 stdlib):
```bash
# Decision brief (routes + weighted FTS5 + 1-hop neighbors + conflicts)
python3 "{{ROOT_OR_REL}}/scripts/query_atoms.py" brief "<your question>" --limit 5 --explain --json

# Keyword / concept search (supports UK/US spelling variants automatically)
python3 "{{ROOT_OR_REL}}/scripts/query_atoms.py" search "{{SAMPLE_QUERY}}" --limit 5 --json

# Exact atom lookup (supports active, retired, and leading-hyphen IDs)
python3 "{{ROOT_OR_REL}}/scripts/query_atoms.py" get <atom-id> --full --json

# Inspect exact transcript passage & clickable video timestamp
python3 "{{ROOT_OR_REL}}/scripts/query_atoms.py" evidence <atom-id> --context-cues 2 --json

# Related actions, prerequisites, measurements, alternatives, and conflicts
python3 "{{ROOT_OR_REL}}/scripts/query_atoms.py" related <atom-id> --json
```

**No-CLI fallback:** Pick 1–3 matching rows in `analysis/symptom-router.md` or `analysis/task-router.md`, inspect the listed `first_read_ids` by exact `"id"` lookup in `insights/atoms.jsonl` (never load the whole file), and check `insights/reconciliation.md` + `insights/relations.jsonl`.
{{VISUAL_EVIDENCE_SECTION}}
## Task → File Map
| Task | Read |
|---|---|
| Core configuration & source caveats | `Insights.md` |
| Primary agent-agnostic contract & limits | `AGENTS.md` |
| Claude Code adapter | `CLAUDE.md` |
| How to run lookups, diagnoses, briefs & audits | `analysis/HOW-TO-RUN.md` |
| Symptom-driven entry routes | `analysis/symptom-router.md` |
| Task-driven entry routes | `analysis/task-router.md` |
| Fact collection template | `analysis/intake.md` |
| Structured output template | `analysis/output-template.md` |
| Evidence-backed branching playbooks | `analysis/playbooks/` |
| Terminology, aliases & confused pairs | `taxonomy/concepts.json` |
| Colliding claims & scope splits | `insights/reconciliation.md` |
| Provenance, snapshot & coverage counts | `README.md` |
| Worked reference example | `analysis/fixtures/sample-output.md` |

## Integration Modes
1. **Agent-agnostic (Codex, Claude Code, Cursor, or any CLI agent):** Point your agent to `{{DEFAULT_LIBRARY_PATH}}/AGENTS.md` and run read-only commands against `{{DEFAULT_LIBRARY_PATH}}/scripts/query_atoms.py`.
2. **Claude Code adapter:** Reference `{{DEFAULT_LIBRARY_PATH}}/CLAUDE.md` from your project's `CLAUDE.md`.
3. **Cursor adapter:** Paste `Read {{DEFAULT_LIBRARY_PATH}}/README.md and enable the {{SLUG}} framework as a Cursor rule in this project.` or attach this directory as a workspace root (`.cursor/rules/{{SLUG}}.mdc`).
