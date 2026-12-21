"""
Stage 6: Deterministic source-level and library-wide validation gates.

Enforces extract schema invariants, verbatim quote verification at exact character
spans, non-swapped timestamps, full cue section coverage, density auditing
(>=2500 words with <10 atoms requires written justification), extraction-log-ten-longest.md,
and library-wide graph/acyclicity/concept/route validation.
"""

from __future__ import annotations

import argparse
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .common import (
    ALLOWED_EVIDENCE_TYPES,
    ALLOWED_KINDS,
    ALLOWED_RELATIONS,
    ALLOWED_SPEAKER_ROLES,
    ALLOWED_STATUSES,
    ALLOWED_VISUAL_DEPS,
    ALLOWED_VISUAL_ROLES,
    extract_clean_body,
    get_build_paths,
    log,
    read_json,
    read_jsonl,
    sha256_file,
    write_json_atomic,
    write_text_atomic,
)

DEICTIC_VISUAL_RE = re.compile(
    r"\b(this version|look at|as you can see|you can see here|right here|on the left|on the right|these two|these three|look closely)\b",
    re.IGNORECASE,
)


def _find_normalized_hint(clean_body: str, quote: str) -> Optional[str]:
    """Locate an approximate whitespace-collapsed match solely to report actionable diagnostics."""
    norm_q = re.sub(r"\s+", " ", quote).strip()
    if len(norm_q) < 12:
        return None
    snippet = norm_q[:40]
    idx = clean_body.lower().find(snippet.lower())
    if idx == -1:
        return None
    return f"near body char {idx}: {clean_body[idx:idx+80]!r}"


def _detect_cycle(edges: List[tuple[str, str]]) -> Optional[List[str]]:
    """Detect directed cycles using DFS; returns cycle node list or None."""
    adj: Dict[str, List[str]] = defaultdict(list)
    for u, v in edges:
        adj[u].append(v)
    state: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    parent: Dict[str, str] = {}

    def dfs(u: str) -> Optional[List[str]]:
        state[u] = 1
        for v in adj.get(u, []):
            if state.get(v, 0) == 1:
                cycle = [v, u]
                cur = u
                while cur in parent and parent[cur] != v:
                    cur = parent[cur]
                    cycle.append(cur)
                cycle.append(v)
                return list(reversed(cycle))
            if state.get(v, 0) == 0:
                parent[v] = u
                res = dfs(v)
                if res:
                    return res
        state[u] = 2
        return None

    for node in list(adj.keys()):
        if state.get(node, 0) == 0:
            res = dfs(node)
            if res:
                return res
    return None


def validate_single_extract(
    extract_path: Path,
    source_meta: Dict[str, Any],
    ws: Path,
    cfg: Dict[str, Any],
) -> List[str]:
    """Validate one per-source extract JSON against all evidence & structural invariants."""
    errors: List[str] = []
    sid = source_meta["id"]
    try:
        ext = read_json(extract_path)
    except Exception as exc:
        return [f"{sid}: invalid JSON ({exc})"]

    for req_key in [
        "schema_version",
        "source_id",
        "source_url",
        "source_date",
        "source_title",
        "clean_sha256",
        "prompt_version",
        "second_pass",
        "review_status",
        "extraction_note",
        "section_coverage",
        "atoms",
        "rejects",
    ]:
        if req_key not in ext:
            errors.append(f"{sid}: missing required key '{req_key}'")

    if ext.get("source_id") != sid:
        errors.append(f"{sid}: source_id mismatch ({ext.get('source_id')})")
    if ext.get("clean_sha256") != source_meta.get("clean_sha256"):
        errors.append(f"{sid}: clean_sha256 mismatch (extract stale relative to transcript)")
    if ext.get("prompt_version") != cfg["prompt_versions"]["extract"]:
        errors.append(f"{sid}: prompt_version mismatch ({ext.get('prompt_version')} != {cfg['prompt_versions']['extract']})")
    if ext.get("second_pass") is not True:
        errors.append(f"{sid}: second_pass must be true")
    if ext.get("review_status") != "reviewed":
        errors.append(f"{sid}: review_status must be 'reviewed' (got {ext.get('review_status')})")
    if len(str(ext.get("extraction_note", "")).strip()) < 20:
        errors.append(f"{sid}: extraction_note must document Pass 2 review changes (>=20 chars)")

    md_path = ws / source_meta["local_path"]
    cues_path = ws / source_meta["cues_path"]
    clean_body, _ = extract_clean_body(md_path)
    cues_doc = read_json(cues_path)
    cues = cues_doc.get("cues", [])
    cue_count = len(cues)

    # Check cue section coverage across the whole transcript
    sections = ext.get("section_coverage", [])
    if not sections:
        errors.append(f"{sid}: section_coverage cannot be empty")
    elif cue_count > 0:
        covered_cues: Set[int] = set()
        for sec in sections:
            cs = sec.get("cue_start", -1)
            ce = sec.get("cue_end", -1)
            if not (0 <= cs <= ce < cue_count):
                errors.append(f"{sid}: invalid section_coverage cue range [{cs}, {ce}] (cue_count={cue_count})")
                continue
            for ci in range(cs, ce + 1):
                covered_cues.add(ci)
        missing_cues = [i for i in range(cue_count) if i not in covered_cues]
        if missing_cues:
            errors.append(f"{sid}: uncovered cues in section_coverage (e.g. {missing_cues[:5]}, total={len(missing_cues)})")

    atoms = ext.get("atoms", [])
    actual_atom_ids = {a.get("id") for a in atoms if a.get("id")}
    sec_atom_ids = {aid for sec in sections for aid in sec.get("covered_atom_ids", [])}
    orphan_cov = sorted(sec_atom_ids - actual_atom_ids)
    uncovered_atoms = sorted(actual_atom_ids - sec_atom_ids)
    if orphan_cov:
        errors.append(f"{sid}: section_coverage references non-existent atom IDs: {orphan_cov}")
    if uncovered_atoms:
        errors.append(f"{sid}: atoms missing from section_coverage[].covered_atom_ids: {uncovered_atoms}")
    word_count = source_meta.get("word_count") or len(clean_body.split())
    if len(atoms) == 0 and not (ext.get("zero_claim_rationale") or "").strip():
        errors.append(f"{sid}: zero atoms requires explicit zero_claim_rationale")
    if word_count >= 2500 and len(atoms) < 10:
        note = (ext.get("extraction_note") or "").lower()
        if "density" not in note and "justification" not in note and not ext.get("zero_claim_rationale"):
            errors.append(
                f"{sid}: thin extraction ({word_count} words, {len(atoms)} atoms < 10) lacks written density justification in extraction_note"
            )

    seen_statements: Set[str] = set()
    for a_idx, atom in enumerate(atoms):
        aid = atom.get("id", f"<missing-{a_idx}>")
        if atom.get("source_id") != sid:
            errors.append(f"{aid}: atom.source_id mismatch")
        if atom.get("kind") not in ALLOWED_KINDS:
            errors.append(f"{aid}: invalid kind '{atom.get('kind')}'")
        if atom.get("status") not in ALLOWED_STATUSES:
            errors.append(f"{aid}: invalid status '{atom.get('status')}'")
        if not str(atom.get("home", "")).strip():
            errors.append(f"{aid}: missing primary home")
        if atom.get("evidence_type") not in ALLOWED_EVIDENCE_TYPES:
            errors.append(f"{aid}: invalid evidence_type '{atom.get('evidence_type')}'")
        if atom.get("speaker_role") not in ALLOWED_SPEAKER_ROLES:
            errors.append(f"{aid}: invalid speaker_role '{atom.get('speaker_role')}'")
        if not atom.get("question_phrases"):
            errors.append(f"{aid}: question_phrases must contain at least 1 entry")
        for field in ["title", "statement", "boundary", "mechanism", "operator_test", "quote"]:
            if not str(atom.get(field, "")).strip():
                errors.append(f"{aid}: missing required field '{field}'")

        stmt_norm = re.sub(r"\s+", " ", str(atom.get("statement", "")).strip().lower())
        if stmt_norm in seen_statements:
            errors.append(f"{aid}: duplicate statement inside source {sid}")
        seen_statements.add(stmt_norm)

        # Verify top-level quote exists verbatim in clean_body
        top_q = atom.get("quote", "")
        if top_q and top_q not in clean_body:
            hint = _find_normalized_hint(clean_body, top_q)
            errors.append(f"{aid}: top-level quote is not an exact substring of clean transcript ({hint or 'not found'})")

        spans = atom.get("evidence_spans", [])
        if not spans:
            errors.append(f"{aid}: evidence_spans must contain at least 1 span")
        for s_idx, sp in enumerate(spans):
            cs = sp.get("cue_start", -1)
            ce = sp.get("cue_end", -1)
            ss = sp.get("start_sec", -1)
            es = sp.get("end_sec", -1)
            c0 = sp.get("clean_char_start", -1)
            c1 = sp.get("clean_char_end", -1)
            sq = sp.get("quote", "")

            if ss < 0 or es < 0 or ss > es:
                errors.append(f"{aid} span[{s_idx}]: invalid/swapped timestamps ({ss} > {es})")
            if cue_count > 0 and not (0 <= cs <= ce < cue_count):
                errors.append(f"{aid} span[{s_idx}]: cue range [{cs}, {ce}] out of bounds (cue_count={cue_count})")
            if not (0 <= c0 < c1 <= len(clean_body)):
                errors.append(f"{aid} span[{s_idx}]: char range [{c0}, {c1}] out of bounds (len={len(clean_body)})")
            else:
                sliced = clean_body[c0:c1]
                if sliced != sq:
                    hint = _find_normalized_hint(clean_body, sq)
                    errors.append(
                        f"{aid} span[{s_idx}]: quote mismatch at clean_body[{c0}:{c1}] "
                        f"(expected={sq[:50]!r}, actual={sliced[:50]!r}; {hint or 'no hint'})"
                    )
                elif cue_count > 0 and 0 <= cs <= ce < cue_count:
                    # Verify span char offsets overlap the declared cue window
                    cue_min = cues[cs]["clean_char_start"]
                    cue_max = cues[ce]["clean_char_end"]
                    if c1 <= cue_min or c0 >= cue_max:
                        errors.append(
                            f"{aid} span[{s_idx}]: char range [{c0}, {c1}] falls outside cue[{cs}..{ce}] range [{cue_min}, {cue_max}]"
                        )

        # Validate visual evidence anchors when framework enables visual_policy
        vis_mode = (cfg.get("visual_policy") or {}).get("mode", "none")
        if vis_mode != "none":
            vdep = atom.get("visual_dependency", "none")
            if vdep not in ALLOWED_VISUAL_DEPS:
                errors.append(f"{aid}: invalid visual_dependency '{vdep}'")
            v_anchors = atom.get("visual_anchors") or []
            if vdep == "required" and not v_anchors:
                errors.append(f"{aid}: visual_dependency='required' demands at least 1 visual_anchor")
            for va_idx, va in enumerate(v_anchors):
                rel_p = str(va.get("asset_path", "")).strip()
                role = va.get("role", "")
                obs = str(va.get("observed_on_screen", "")).strip()
                ts = va.get("timestamp_sec", -1)
                if role not in ALLOWED_VISUAL_ROLES:
                    errors.append(f"{aid} visual_anchors[{va_idx}]: invalid role '{role}'")
                if len(obs) < 15:
                    errors.append(f"{aid} visual_anchors[{va_idx}]: observed_on_screen must be >= 15 chars")
                if not isinstance(ts, (int, float)) or ts < 0:
                    errors.append(f"{aid} visual_anchors[{va_idx}]: invalid timestamp_sec '{ts}'")
                full_p = ws / rel_p
                if not rel_p or not full_p.exists():
                    errors.append(f"{aid} visual_anchors[{va_idx}]: missing asset file '{rel_p}'")
                elif va.get("asset_sha256"):
                    actual_sha = sha256_file(full_p)
                    if actual_sha != va["asset_sha256"]:
                        errors.append(f"{aid} visual_anchors[{va_idx}]: SHA-256 mismatch on '{rel_p}'")

    return errors


def write_coverage_and_ten_longest(ws: Path, reports_dir: Path, catalog: Dict[str, Any], extracts_by_id: Dict[str, Dict[str, Any]]) -> None:
    """Write insights/extraction-log-ten-longest.md and reports/source-coverage.json."""
    sources = catalog.get("sources", [])
    coverage_rows: List[Dict[str, Any]] = []
    for s in sources:
        sid = s["id"]
        ext = extracts_by_id.get(sid)
        atoms = ext.get("atoms", []) if ext else []
        rejects = ext.get("rejects", []) if ext else []
        coverage_rows.append({
            "id": sid,
            "title": s["title"],
            "series": s.get("series"),
            "date": s.get("date"),
            "fetch_status": s.get("fetch_status"),
            "word_count": s.get("word_count") or 0,
            "cue_count": s.get("cue_count") or 0,
            "extracted": ext is not None,
            "review_status": ext.get("review_status") if ext else None,
            "atom_count": len(atoms),
            "reject_count": len(rejects),
            "unresolved_count": len(ext.get("unresolved_passages", [])) if ext else 0,
        })
    write_json_atomic(reports_dir / "source-coverage.json", coverage_rows)

    usable = [r for r in coverage_rows if r["fetch_status"] in ("fetched", "partial")]
    top10 = sorted(usable, key=lambda x: -x["word_count"])[:10]
    lines = [
        "# Extraction Log: Ten Longest Sources & Full Coverage",
        "",
        "Density check flags any source >= 2,500 words with fewer than 10 atoms unless justified in `extraction_note`.",
        "",
        "| Rank | Source | Title | Words | Atoms | Rejects | Review |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for rank, r in enumerate(top10, start=1):
        lines.append(
            f"| {rank} | `{r['id']}` | {r['title'].replace('|', '/')} | {r['word_count']} | {r['atom_count']} | {r['reject_count']} | `{r['review_status']}` |"
        )
    lines.append("")
    for r in top10:
        ext = extracts_by_id.get(r["id"])
        if not ext:
            continue
        lines.append(f"## {r['id']} — {r['title']}")
        lines.append("")
        lines.append(ext.get("extraction_note", ""))
        lines.append("")
    lines.extend([
        "## All Catalog Sources Coverage",
        "",
        "| ID | Fetch | Words | Atoms | Rejects | Review |",
        "|---|---|---:|---:|---:|---|",
    ])
    for r in coverage_rows:
        lines.append(
            f"| `{r['id']}` | `{r['fetch_status']}` | {r['word_count']} | {r['atom_count']} | {r['reject_count']} | `{r['review_status'] or 'none'}` |"
        )
    lines.append("")
    write_text_atomic(ws / "insights" / "extraction-log-ten-longest.md", "\n".join(lines))


def validate_workspace(slug: str, scope: str = "source", workspace_override: Optional[Path] = None) -> Dict[str, Any]:
    """Run deterministic validation across source extracts and/or full cross-source synthesis."""
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = workspace_override or paths["workspace"]
    catalog = read_json(ws / "corpus" / "catalog.json")

    all_errors: List[str] = []
    warnings: List[str] = []
    extracts_by_id: Dict[str, Dict[str, Any]] = {}
    all_atoms: List[Dict[str, Any]] = []
    seen_atom_ids: Set[str] = set()

    sources = catalog.get("sources", [])
    log("validate", f"Running scope={scope} validation across {len(sources)} catalog sources...")

    for src in sources:
        sid = src["id"]
        if src.get("fetch_status") not in ("fetched", "partial"):
            continue
        ext_path = ws / "insights" / "extracts" / f"{sid}.json"
        if not ext_path.exists():
            all_errors.append(f"{sid}: missing extract file {ext_path}")
            continue
        errs = validate_single_extract(ext_path, src, ws, cfg)
        all_errors.extend(errs)
        ext = read_json(ext_path)
        extracts_by_id[sid] = ext
        for atom in ext.get("atoms", []):
            aid = atom["id"]
            if aid in seen_atom_ids:
                all_errors.append(f"{aid}: duplicate atom ID across sources")
            seen_atom_ids.add(aid)
            all_atoms.append(atom)

    # Check orphan extract files not in catalog
    for ext_file in sorted((ws / "insights" / "extracts").glob("*.json")):
        if ext_file.stem not in {s["id"] for s in sources}:
            all_errors.append(f"orphan extract not in catalog: {ext_file.name}")

    # Include retired atoms when validating historical link endpoints
    retired_rows = read_jsonl(ws / "insights" / "retired.jsonl")
    retired_ids = {r["id"] for r in retired_rows if "id" in r}
    known_ids = seen_atom_ids | retired_ids

    # Validate extract-level implement links
    for atom in all_atoms:
        if atom.get("status") == "active" and (cfg.get("visual_policy") or {}).get("mode", "none") != "none":
            if DEICTIC_VISUAL_RE.search(atom.get("quote", "")) and not atom.get("visual_anchors"):
                # Allow an explicit visual_audit_note (>= 20 chars) when keyframes were inspected
                # and confirmed to be talking-head-only (spoken idiom, not pointing at a visual artifact).
                if len(str(atom.get("visual_audit_note", "")).strip()) < 20:
                    warnings.append(
                        f"{atom['id']}: quote uses deictic visual wording with no visual_anchors attached; verify whether visual_dependency should be 'required'"
                    )
        for link_id in atom.get("implements_insights", []) + atom.get("implemented_by_tactics", []):
            if link_id not in known_ids:
                all_errors.append(f"{atom['id']}: unresolved inline link '{link_id}'")

    write_coverage_and_ten_longest(ws, paths["reports"], catalog, extracts_by_id)

    if scope == "library":
        # Home distribution checks (prevent 2,179-atom misc catch-all pitfalls)
        by_home: Dict[str, int] = defaultdict(int)
        for atom in all_atoms:
            if atom.get("status") == "active":
                h = atom["home"]
                by_home[h] += 1
                if h.startswith("misc/") or h == "misc":
                    all_errors.append(f"{atom['id']}: disallowed misc catch-all home '{h}'")
        for h, cnt in by_home.items():
            if cnt > 60:
                warnings.append(f"Home '{h}' has {cnt} active atoms (>60); consider splitting by decision.")

        # Validate relations.jsonl + cycle checks on requires & supersedes
        rel_path = ws / "insights" / "relations.jsonl"
        relations = read_jsonl(rel_path)
        requires_edges: List[tuple[str, str]] = []
        supersedes_edges: List[tuple[str, str]] = []
        for idx, rel in enumerate(relations):
            if rel.get("relation") not in ALLOWED_RELATIONS:
                all_errors.append(f"relations[{idx}]: invalid relation '{rel.get('relation')}'")
            if not str(rel.get("reason", "")).strip():
                all_errors.append(f"relations[{idx}]: missing reason")
            u, v = rel.get("from_id", ""), rel.get("to_id", "")
            if u not in known_ids or v not in known_ids:
                all_errors.append(f"relations[{idx}]: unresolved endpoint {u} -> {v}")
            if u == v:
                all_errors.append(f"relations[{idx}]: self-loop on {u}")
            if rel.get("relation") == "requires":
                requires_edges.append((u, v))
            if rel.get("relation") == "supersedes":
                supersedes_edges.append((u, v))

        cyc_req = _detect_cycle(requires_edges)
        if cyc_req:
            all_errors.append(f"Circular 'requires' dependency detected: {' -> '.join(cyc_req)}")
        cyc_sup = _detect_cycle(supersedes_edges)
        if cyc_sup:
            all_errors.append(f"Circular 'supersedes' chain detected: {' -> '.join(cyc_sup)}")

        # Validate patterns.jsonl
        patterns = read_jsonl(ws / "insights" / "patterns.jsonl")
        for pat in patterns:
            pid = pat.get("id", "<unknown>")
            if len(pat.get("supporting_ids", [])) < 2:
                all_errors.append(f"pattern {pid}: must reference >= 2 supporting_ids")
            for aid in pat.get("supporting_ids", []) + pat.get("limiting_ids", []):
                if aid not in known_ids:
                    all_errors.append(f"pattern {pid}: unresolved atom ID '{aid}'")

        # Validate reconciliation.jsonl
        recs = read_jsonl(ws / "insights" / "reconciliation.jsonl")
        for rec in recs:
            rid = rec.get("id", "<unknown>")
            if len(rec.get("atom_ids", [])) < 2:
                all_errors.append(f"reconciliation {rid}: must reference >= 2 atom_ids")
            for aid in rec.get("atom_ids", []):
                if aid not in known_ids:
                    all_errors.append(f"reconciliation {rid}: unresolved atom ID '{aid}'")

        # Validate taxonomy/concepts.json & analysis/routes.json
        concepts_path = ws / "taxonomy" / "concepts.json"
        if concepts_path.exists():
            cdoc = read_json(concepts_path)
            for c in cdoc.get("concepts", []):
                for aid in c.get("anchor_atom_ids", []):
                    if aid not in known_ids:
                        all_errors.append(f"concept '{c.get('concept')}': unresolved anchor_atom_id '{aid}'")

        routes_path = ws / "analysis" / "routes.json"
        if routes_path.exists():
            rdoc = read_json(routes_path)
            for r in rdoc.get("symptom_routes", []) + rdoc.get("task_routes", []):
                for aid in r.get("first_read_ids", []):
                    if aid not in known_ids:
                        all_errors.append(f"route '{r.get('id')}': unresolved first_read_id '{aid}'")

    report = {
        "slug": slug,
        "scope": scope,
        "extract_count": len(extracts_by_id),
        "atom_count": len(all_atoms),
        "error_count": len(all_errors),
        "warning_count": len(warnings),
        "errors": all_errors,
        "warnings": warnings,
    }
    write_json_atomic(paths["reports"] / "validation.json", report)

    for w in warnings:
        log("validate", f"WARNING: {w}")
    if all_errors:
        for e in all_errors[:30]:
            log("validate", f"ERROR: {e}")
        raise SystemExit(f"[validate] FAILED with {len(all_errors)} errors (see {paths['reports'] / 'validation.json'})")

    log("validate", f"PASSED ({len(extracts_by_id)} extracts, {len(all_atoms)} atoms, 0 errors)")
    return report


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Validate per-source extracts and library synthesis")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--scope", default="source", choices=["source", "library"])
    args = parser.parse_args(argv)
    validate_workspace(args.slug, scope=args.scope)


if __name__ == "__main__":
    main()
