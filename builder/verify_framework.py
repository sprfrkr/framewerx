"""
Stage 9a: Deterministic end-to-end consistency, provenance, SQLite integrity,
and portability verifier for compiled frameworks.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .common import (
    extract_clean_body,
    get_build_paths,
    is_icloud_conflict_name,
    log,
    purge_icloud_conflicts,
    read_json,
    read_jsonl,
    resolve_publish_root,
    run_cmd,
    write_json_atomic,
)
from .scaffold_framework_docs import scaffold_docs


def _extract_ids_from_markdown_list(md_path: Path) -> List[str]:
    """Extract bulleted `- `atom-id`` entries from taxonomy/map.md or index.md."""
    ids: List[str] = []
    for line in md_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("- `") and s.endswith("`"):
            ids.append(s[3:-1])
    return ids


def verify_library_dir(
    lib_dir: Path,
    update_manifest_status: bool = False,
    dest_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run all deterministic integrity, provenance, SQLite, and CLI portability checks."""
    errors: List[str] = []
    manifest_path = lib_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"[verify] Missing manifest.json in {lib_dir}")
    manifest = read_json(manifest_path)
    slug = manifest["slug"]
    log("verify", f"Verifying library '{slug}' at {lib_dir} (rev={manifest['build_revision']})")

    # Agent-agnostic core files are mandatory; editor-specific adapters are validated when present.
    required_files = [
        "00-START-HERE.md",
        "README.md",
        "AGENTS.md",
        "Insights.md",
        "manifest.json",
        "corpus/catalog.json",
        "corpus/source-reconciliation.md",
        "corpus/gaps.md",
        "insights/atoms.jsonl",
        "insights/rejects.jsonl",
        "insights/retired.jsonl",
        "insights/relations.jsonl",
        "insights/patterns.jsonl",
        "insights/reconciliation.jsonl",
        "insights/reconciliation.md",
        "insights/atoms.db",
        "insights/id-registry.json",
        "insights/extraction-log-ten-longest.md",
        "taxonomy/map.md",
        "taxonomy/concepts.json",
        "analysis/routes.json",
        "analysis/symptom-router.md",
        "analysis/task-router.md",
        "analysis/HOW-TO-RUN.md",
        "analysis/intake.md",
        "analysis/output-template.md",
        "scripts/query_atoms.py",
    ]
    for rel in required_files:
        if not (lib_dir / rel).exists():
            errors.append(f"Missing required artifact: {rel}")

    if errors:
        raise SystemExit(f"[verify] FAILED missing required files: {errors}")

    # Reject stray temp visual folders or macOS iCloud conflict placeholders before publication
    for bad_dir in ("tmp_media", "tmp_sheets"):
        if (lib_dir / bad_dir).exists():
            errors.append(f"Temporary visual directory must not be published: {bad_dir}/")
    for dirpath, dirnames, filenames in os.walk(lib_dir, followlinks=False):
        for dn in dirnames:
            if dn in ("tmp_media", "tmp_sheets"):
                rel_d = (Path(dirpath) / dn).relative_to(lib_dir)
                errors.append(f"Temporary visual directory must not be published: {rel_d}/")
        for fn in filenames:
            if is_icloud_conflict_name(fn):
                rel_p = (Path(dirpath) / fn).relative_to(lib_dir)
                errors.append(f"Stray iCloud conflict file present: {rel_p}")

    # 1. Exact ID set parity across extracts -> atoms.jsonl -> SQLite -> FTS -> taxonomy/map.md
    catalog = read_json(lib_dir / "corpus" / "catalog.json")
    atoms = read_jsonl(lib_dir / "insights" / "atoms.jsonl")
    retired = read_jsonl(lib_dir / "insights" / "retired.jsonl")
    recons = read_jsonl(lib_dir / "insights" / "reconciliation.jsonl")
    relations = read_jsonl(lib_dir / "insights" / "relations.jsonl")
    patterns = read_jsonl(lib_dir / "insights" / "patterns.jsonl")
    routes_doc = read_json(lib_dir / "analysis" / "routes.json")
    concepts_doc = read_json(lib_dir / "taxonomy" / "concepts.json")

    jsonl_ids = [a["id"] for a in atoms]
    if len(jsonl_ids) != len(set(jsonl_ids)):
        errors.append("Duplicate atom IDs in insights/atoms.jsonl")
    jsonl_id_set = set(jsonl_ids)
    retired_id_set = {r["id"] for r in retired}
    all_known_ids = jsonl_id_set | retired_id_set

    # Verify source-to-extract parity and verbatim quote provenance
    extract_active_ids: Set[str] = set()
    for src in catalog.get("sources", []):
        sid = src["id"]
        if src.get("fetch_status") not in ("fetched", "partial"):
            continue
        ext_path = lib_dir / "insights" / "extracts" / f"{sid}.json"
        if not ext_path.exists():
            errors.append(f"Missing extract for usable source {sid}")
            continue
        ext = read_json(ext_path)
        clean_body, _ = extract_clean_body(lib_dir / src["local_path"])
        for a in ext.get("atoms", []):
            if a.get("status") == "active":
                extract_active_ids.add(a["id"])
            for sp in a.get("evidence_spans", []):
                if clean_body[sp["clean_char_start"] : sp["clean_char_end"]] != sp["quote"]:
                    errors.append(f"Quote mismatch in {a['id']} during verify")

    if extract_active_ids != jsonl_id_set:
        errors.append(
            f"ID mismatch extracts vs atoms.jsonl: diff={sorted(extract_active_ids ^ jsonl_id_set)[:10]}"
        )

    # Check taxonomy/map.md and subcategory index parity
    map_ids = _extract_ids_from_markdown_list(lib_dir / "taxonomy" / "map.md")
    if set(map_ids) != jsonl_id_set or len(map_ids) != len(jsonl_ids):
        errors.append("taxonomy/map.md ID set does not exactly match atoms.jsonl")

    # Check SQLite integrity, FTS5 parity, and count parity
    conn = sqlite3.connect(f"file:{lib_dir / 'insights' / 'atoms.db'}?mode=ro", uri=True)
    ic = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if ic != "ok":
        errors.append(f"SQLite integrity_check failed: {ic}")
    db_ids = {r[0] for r in conn.execute("SELECT id FROM atoms WHERE status = 'active'").fetchall()}
    fts_ids = {r[0] for r in conn.execute("SELECT id FROM atoms_fts").fetchall()}
    if db_ids != jsonl_id_set:
        errors.append("SQLite atoms table ID set differs from atoms.jsonl")
    if fts_ids != jsonl_id_set:
        errors.append("SQLite atoms_fts ID set differs from atoms.jsonl")
    db_rev = conn.execute("SELECT value FROM library_meta WHERE key = 'build_revision'").fetchone()[0]
    if db_rev != manifest["build_revision"]:
        errors.append(f"SQLite build_revision {db_rev} != manifest {manifest['build_revision']}")
    # Verify visual assets & atom_visuals parity when table exists
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "atom_visuals" in tables:
        av_rows = conn.execute("SELECT atom_id, asset_path, asset_sha256 FROM atom_visuals").fetchall()
        expected_va = sum(len(a.get("visual_anchors") or []) for a in atoms)
        if len(av_rows) != expected_va:
            errors.append(f"SQLite atom_visuals count ({len(av_rows)}) != atoms.jsonl visual_anchors ({expected_va})")
        for aid, rel_p, exp_sha in av_rows:
            fp = lib_dir / rel_p
            if not fp.exists():
                errors.append(f"Missing visual asset for {aid}: {rel_p}")
            elif exp_sha:
                from .common import sha256_file
                if sha256_file(fp) != exp_sha:
                    errors.append(f"Visual asset SHA-256 mismatch for {aid}: {rel_p}")
    conn.close()

    # Check citations inside routes, reconciliation, patterns, concepts, playbooks, and fixtures
    for r in routes_doc.get("symptom_routes", []) + routes_doc.get("task_routes", []):
        for aid in r.get("first_read_ids", []):
            if aid not in jsonl_id_set:
                errors.append(f"Route {r['id']} cites non-active/missing ID {aid}")
        if r.get("playbook") and not (lib_dir / r["playbook"]).exists():
            errors.append(f"Route {r['id']} points to missing playbook {r['playbook']}")

    for rec in recons:
        for aid in rec.get("atom_ids", []):
            if aid not in all_known_ids:
                errors.append(f"Reconciliation {rec['id']} cites missing ID {aid}")

    for pat in patterns:
        for aid in pat.get("supporting_ids", []) + pat.get("limiting_ids", []):
            if aid not in all_known_ids:
                errors.append(f"Pattern {pat['id']} cites missing ID {aid}")

    for rel in relations:
        if rel["from_id"] not in all_known_ids or rel["to_id"] not in all_known_ids:
            errors.append(f"Relation {rel['from_id']}->{rel['to_id']} cites missing ID")

    # Verify manifest counts match exact computed counts
    mcounts = manifest["counts"]
    if mcounts["atoms_active"] != len(atoms):
        errors.append(f"manifest counts.atoms_active ({mcounts['atoms_active']}) != {len(atoms)}")
    if mcounts["atoms_retired"] != len(retired):
        errors.append(f"manifest counts.atoms_retired ({mcounts['atoms_retired']}) != {len(retired)}")

    # Portability test: invoke scripts/query_atoms.py from an external temporary directory with spaces in path
    if atoms:
        sample_id = atoms[0]["id"]
        sample_home = atoms[0]["home"]
        sample_term = "activation"
        if concepts_doc.get("concepts"):
            sample_term = concepts_doc["concepts"][0]["concept"]
        sample_brief = f"how should we apply {sample_term}"
        with tempfile.TemporaryDirectory(prefix="portability test ") as tmpdir:
            qscript = str(lib_dir / "scripts" / "query_atoms.py")
            for cmd_args in [
                ["get", sample_id, "--json"],
                ["search", sample_term, "--limit", "3", "--json"],
                ["home", sample_home, "--json"],
                ["related", sample_id, "--json"],
                ["evidence", sample_id, "--json"],
                ["brief", sample_brief, "--limit", "3", "--explain", "--json"],
            ]:
                res = run_cmd(["python3", qscript, *cmd_args], timeout_sec=15, cwd=Path(tmpdir))
                if res.returncode != 0:
                    errors.append(f"query_atoms.py {cmd_args[0]} failed from external dir: {res.stderr.strip()}")
                    continue
                try:
                    parsed = json.loads(res.stdout)
                    if parsed.get("retrieval_mode") != "sqlite_fts5":
                        errors.append(f"query_atoms.py {cmd_args[0]} did not use sqlite_fts5 ({parsed.get('retrieval_mode')})")
                except Exception as exc:
                    errors.append(f"query_atoms.py {cmd_args[0]} invalid JSON ({exc})")

    # Verify mandatory agent-agnostic docs plus optional IDE adapters when present
    core_docs = [
        "00-START-HERE.md",
        "README.md",
        "AGENTS.md",
        "Insights.md",
    ]
    optional_adapters = [
        "CLAUDE.md",
        f".cursor/rules/{slug}.mdc",
        f"cursor-rule/{slug}.mdc.template",
    ]
    for doc_rel in core_docs + [rel for rel in optional_adapters if (lib_dir / rel).exists()]:
        doc_path = lib_dir / doc_rel
        if not doc_path.exists():
            errors.append(f"Missing required consumer doc: {doc_rel}")
            continue
        doc_text = doc_path.read_text(encoding="utf-8")
        if not doc_text.strip():
            errors.append(f"Empty required consumer doc: {doc_rel}")
        if "{{" in doc_text or "}}" in doc_text:
            errors.append(f"Unresolved template placeholder in {doc_rel}")
        if "Reference Library Reference Library" in doc_text:
            errors.append(f"Duplicate 'Reference Library' title in {doc_rel}")
        if "[None .. None)" in doc_text:
            errors.append(f"Unformatted raw snapshot window '[None .. None)' in {doc_rel}")
        if re.search(r"[A-Za-z0-9]\.\.(?:\s|$)", doc_text):
            errors.append(f"Accidental double period '..' in {doc_rel}")
        # Validate Cursor rule YAML frontmatter cleanly when .mdc adapters are present
        if doc_rel.endswith((".mdc", ".mdc.template")):
            if not doc_text.startswith("---\n") or "\n---\n" not in doc_text[4:]:
                errors.append(f"Missing YAML frontmatter delimiters in {doc_rel}")
            else:
                fm = doc_text[4 : doc_text.index("\n---\n", 4)]
                if "description:" not in fm or "alwaysApply:" not in fm:
                    errors.append(f"Incomplete frontmatter (description/alwaysApply) in {doc_rel}")
                if doc_rel.endswith(".mdc") and "alwaysApply: true" not in fm:
                    errors.append(f"Workspace rule {doc_rel} must set alwaysApply: true")
                if doc_rel.endswith(".mdc.template") and "alwaysApply: false" not in fm:
                    errors.append(f"Project rule template {doc_rel} must default to alwaysApply: false")
    readme_text = (lib_dir / "README.md").read_text(encoding="utf-8") if (lib_dir / "README.md").exists() else ""
    if "scripts/query_atoms.py" not in readme_text or "AGENTS.md" not in readme_text:
        errors.append("README.md is missing agent-agnostic AGENTS.md / query_atoms.py reference")
    if "Agent Setup Instructions" not in readme_text:
        errors.append("README.md is missing Agent Setup Instructions section")

    if errors:
        for e in errors[:25]:
            log("verify", f"ERROR: {e}")
        raise SystemExit(f"[verify] FAILED with {len(errors)} error(s)")

    counts = manifest["counts"]
    rel_status = "verified_complete" if (counts["sources_gap"] == 0 and counts["sources_partial"] == 0) else "verified_partial"
    if update_manifest_status:
        manifest["release_status"] = rel_status
        write_json_atomic(manifest_path, manifest)
        # Keep generated status blocks in README.md, 00-START-HERE.md, and Insights.md synced with release_status
        scaffold_docs(slug, target_dir=lib_dir, dest_root=dest_root)
        purge_icloud_conflicts(lib_dir)

    log("verify", f"PASSED ({rel_status}): {counts['atoms_active']} active atoms, 0 errors.")
    return {"slug": slug, "release_status": rel_status, "counts": counts, "errors": []}


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Verify compiled framework consistency and portability")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--target", default="staged", choices=["staged", "live", "path"])
    parser.add_argument("--path", default=None)
    parser.add_argument("--dest-root", default=None)
    parser.add_argument("--update-status", action="store_true")
    args = parser.parse_args(argv)

    dest_opt = Path(args.dest_root) if args.dest_root else None
    paths = get_build_paths(args.slug)
    if args.target == "staged":
        lib_dir = paths["staged"]
        update = True if not args.update_status else args.update_status
    elif args.target == "live":
        lib_dir = resolve_publish_root(dest_opt) / args.slug
        update = args.update_status
    else:
        lib_dir = Path(args.path)
        update = args.update_status

    verify_library_dir(lib_dir, update_manifest_status=update, dest_root=dest_opt)


if __name__ == "__main__":
    main()
