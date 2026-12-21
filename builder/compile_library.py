"""
Stage 8a: Deterministic library compiler.

Reads reviewed build inputs in .build/<slug>/workspace/ and compiles a clean,
self-contained staging artifact in .build/<slug>/staged/:
  - insights/atoms.jsonl (sorted canonical active records)
  - insights/rejects.jsonl
  - insights/retired.jsonl
  - insights/relations.jsonl (inline + curated edges deduplicated)
  - insights/reconciliation.md (rendered from insights/reconciliation.jsonl)
  - insights/id-registry.json (immutable ID preservation)
  - taxonomy/map.md, taxonomy/<category>/README.md, taxonomy/<category>/<subcat>/index.md
  - analysis/symptom-router.md, analysis/task-router.md (rendered from analysis/routes.json)
  - insights/atoms.db (fresh SQLite 3 database with foreign keys, indexes & FTS5)
  - manifest.json (revision hash, tool versions, exact coverage counts)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .common import (
    BUILDER_REPO_ROOT,
    copytree_ignore_icloud,
    get_build_paths,
    log,
    purge_icloud_conflicts,
    read_json,
    read_jsonl,
    safe_rmtree,
    sha256_file,
    utc_now_iso,
    write_json_atomic,
    write_jsonl_atomic,
    write_text_atomic,
)
from .validate_extracts import validate_workspace

KIND_ORDER = [
    "framework",
    "definition",
    "insight",
    "metric",
    "diagnostic",
    "tactic",
    "anti-pattern",
]


def _update_id_registry(
    registry_path: Path,
    atoms: List[Dict[str, Any]],
    retired: List[Dict[str, Any]],
    source_hashes: Dict[str, str],
) -> Dict[str, Any]:
    """Maintain immutable ID allocations and reject silent ID reassignment across sources."""
    registry: Dict[str, Any] = (
        read_json(registry_path) if registry_path.exists() else {"schema_version": "1.0.0", "ids": {}}
    )
    entries = registry.setdefault("ids", {})

    for atom in atoms:
        aid = atom["id"]
        sid = atom["source_id"]
        existing = entries.get(aid)
        if existing and existing.get("source_id") != sid:
            raise SystemExit(
                f"[error] Immutable ID violation: '{aid}' was previously minted for '{existing.get('source_id')}', cannot reassign to '{sid}'."
            )
        entries[aid] = {
            "source_id": sid,
            "status": atom["status"],
            "revision": atom.get("revision", 1),
            "source_sha256": source_hashes.get(sid, ""),
        }

    for ret in retired:
        rid = ret["id"]
        entries[rid] = {
            "source_id": ret.get("source_id", ""),
            "status": ret.get("status", "retired"),
            "replaced_by": ret.get("replaced_by", []),
            "retired_at_revision": ret.get("retired_at_revision", ""),
        }
    write_json_atomic(registry_path, registry)
    return registry


def _render_taxonomy(
    staged: Path,
    atoms: List[Dict[str, Any]],
    category_blurbs: Dict[str, str],
    subcat_blurbs: Dict[str, str],
) -> None:
    """Write ID-only taxonomy/map.md, category READMEs (with distinct ID counts), and subcategory index.md files."""
    tax_dir = staged / "taxonomy"
    tax_dir.mkdir(parents=True, exist_ok=True)

    by_home: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_category: Dict[str, Dict[str, Set[str]]] = defaultdict(lambda: defaultdict(set))
    for a in atoms:
        if a.get("status") != "active":
            continue
        h = a["home"]
        by_home[h].append(a)
        cat = h.split("/", 1)[0] if "/" in h else h
        by_category[cat][h].add(a["id"])

    map_lines = [
        "# Taxonomy Map",
        "",
        "Primary home -> distinct active atom IDs (alphabetical). Statements live in `insights/atoms.jsonl` and `insights/atoms.db`.",
        "",
    ]
    for home in sorted(by_home.keys()):
        group = sorted(by_home[home], key=lambda x: x["id"])
        map_lines.append(f"## {home} ({len({g['id'] for g in group})})")
        map_lines.append("")
        if home in subcat_blurbs:
            map_lines.append(subcat_blurbs[home])
            map_lines.append("")
        for g in group:
            map_lines.append(f"- `{g['id']}`")
        map_lines.append("")
    write_text_atomic(tax_dir / "map.md", "\n".join(map_lines))

    # Subcategory index files (ID-only grouped by kind)
    for home, group in sorted(by_home.items()):
        folder = tax_dir / home
        folder.mkdir(parents=True, exist_ok=True)
        distinct_ids = sorted({g["id"] for g in group})
        blurb = subcat_blurbs.get(home, f"Decision claims under `{home}`.")
        lines = [
            f"# {home}",
            "",
            blurb,
            "",
            f"Distinct active atoms: {len(distinct_ids)}. Inspect claims via `scripts/query_atoms.py get <id>` or `insights/atoms.jsonl`.",
            "",
        ]
        by_kind: Dict[str, List[str]] = defaultdict(list)
        for g in sorted(group, key=lambda x: x["id"]):
            by_kind[g["kind"]].append(g["id"])
        for kind in KIND_ORDER:
            ids = by_kind.get(kind, [])
            if not ids:
                continue
            lines.append(f"## {kind}")
            lines.append("")
            for aid in ids:
                lines.append(f"- `{aid}`")
            lines.append("")
        write_text_atomic(folder / "index.md", "\n".join(lines))

    # Category READMEs using exact distinct ID counts
    for cat, sub_map in sorted(by_category.items()):
        cat_dir = tax_dir / cat
        cat_dir.mkdir(parents=True, exist_ok=True)
        question = category_blurbs.get(cat, f"Which `{cat}` decision claims apply to your product?")
        total_distinct = len({aid for id_set in sub_map.values() for aid in id_set})
        lines = [
            f"# {cat}",
            "",
            question,
            "",
            f"Each atom has one primary home. Distinct active atoms in `{cat}`: {total_distinct}.",
            "",
            "## Subcategories",
            "",
        ]
        for home in sorted(sub_map.keys()):
            sub = home.split("/", 1)[1] if "/" in home else "general"
            sub_blurb = subcat_blurbs.get(home, "")
            suffix = f" — {sub_blurb}" if sub_blurb else ""
            lines.append(f"- [`{home}`]({sub}/index.md){suffix} ({len(sub_map[home])} distinct atoms)")
        lines.append("")
        write_text_atomic(cat_dir / "README.md", "\n".join(lines))


def _render_routers(staged: Path, routes_doc: Dict[str, Any]) -> int:
    """Render analysis/symptom-router.md and analysis/task-router.md deterministically from routes.json."""
    analysis_dir = staged / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    count = 0

    def render_table(title: str, intro: str, rows: List[Dict[str, Any]]) -> str:
        lines = [
            f"# {title}",
            "",
            intro,
            "",
            "Also cross-check with `scripts/query_atoms.py brief \"<question>\"` so cross-home claims and conflicts are never missed.",
            "",
            "| Route ID | Question / Situation | First-Read IDs | Taxonomy Homes | Playbook / Related |",
            "|---|---|---|---|---|",
        ]
        for r in rows:
            q_preview = "; ".join(r.get("example_questions", [])[:2]).replace("|", "/")
            fids = ", ".join(f"`{i}`" for i in r.get("first_read_ids", []))
            homes = ", ".join(f"`taxonomy/{h}/index.md`" for h in r.get("homes", []))
            pb = f"`{r['playbook']}`" if r.get("playbook") else "—"
            rel = ", ".join(f"`{x}`" for x in r.get("related_routes", []))
            extra = pb if rel == "" else f"{pb} (related: {rel})"
            lines.append(f"| `{r['id']}` | **{r['title']}**: {q_preview} | {fids} | {homes} | {extra} |")
        lines.append("")
        return "\n".join(lines)

    s_rows = routes_doc.get("symptom_routes", [])
    t_rows = routes_doc.get("task_routes", [])
    count = len(s_rows) + len(t_rows)
    write_text_atomic(
        analysis_dir / "symptom-router.md",
        render_table(
            "Symptom Router",
            "Start with 1 primary row and up to 2 related rows matching the observed symptom or problem.",
            s_rows,
        ),
    )
    write_text_atomic(
        analysis_dir / "task-router.md",
        render_table(
            "Task Router",
            "Start with the row matching the task, workflow, or decision you are designing or auditing.",
            t_rows,
        ),
    )
    return count


def _render_reconciliation_md(
    staged: Path,
    recons: List[Dict[str, Any]],
    atom_meta_by_id: Optional[Dict[str, Dict[str, Any]]] = None,
) -> None:
    """Render insights/reconciliation.md from insights/reconciliation.jsonl with channel attribution."""
    lines = [
        "# Reconciliation",
        "",
        "Authoritative index of colliding claims, scope splits, and non-averaged source-local rules.",
        "Every ID below exists in `insights/atoms.jsonl` (or `insights/retired.jsonl`).",
        "",
    ]
    if not recons:
        lines.append("No cross-claim collisions recorded yet.")
    else:
        meta_map = atom_meta_by_id or {}
        for r in recons:
            formatted_claims: List[str] = []
            involved_channels: List[str] = []
            for aid in r["atom_ids"]:
                am = meta_map.get(aid, {})
                ch_lbl = str(am.get("channel_label") or "").strip()
                if ch_lbl:
                    formatted_claims.append(f"`{aid}` ({ch_lbl})")
                    if ch_lbl not in involved_channels:
                        involved_channels.append(ch_lbl)
                else:
                    formatted_claims.append(f"`{aid}`")
            ids_str = ", ".join(formatted_claims)
            lines.extend([
                f"## {r['id']} — {r['title']}",
                "",
                f"- **Claims:** {ids_str}",
            ])
            if len(involved_channels) > 1:
                lines.append(f"- **Channels involved:** {' vs '.join(involved_channels)} (`cross-channel`)")
            lines.extend([
                f"- **Resolution status:** `{r['resolution_status']}`",
                f"- **Apparent tension:** {r['apparent_tension']}",
                f"- **Separating condition:** {r['separating_condition']}",
                f"- **Discriminating evidence:** {r['discriminating_evidence']}",
            ])
            if r.get("do_not_average"):
                lines.append(f"- **Do not average:** {r['do_not_average']}")
            lines.append("")
    write_text_atomic(staged / "insights" / "reconciliation.md", "\n".join(lines))


def _build_sqlite_db(
    db_path: Path,
    slug: str,
    build_revision: str,
    window: Dict[str, Any],
    catalog: Dict[str, Any],
    atoms: List[Dict[str, Any]],
    retired: List[Dict[str, Any]],
    relations: List[Dict[str, Any]],
    rejects: List[Dict[str, Any]],
    patterns: List[Dict[str, Any]],
    recons: List[Dict[str, Any]],
    concepts_doc: Dict[str, Any],
    routes_doc: Dict[str, Any],
) -> None:
    """Build a fresh staged SQLite 3 database with FTS5, foreign keys, and indexes."""
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(
        """
        CREATE TABLE library_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE sources (
            source_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            channel_id TEXT DEFAULT '',
            channel_label TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            published_date TEXT NOT NULL,
            series TEXT,
            duration_seconds REAL,
            word_count INTEGER,
            cue_count INTEGER,
            local_path TEXT,
            cues_path TEXT,
            caption_type TEXT,
            caption_lang TEXT,
            fetch_status TEXT NOT NULL,
            gap_reason TEXT,
            raw_sha256 TEXT,
            clean_sha256 TEXT
        );

        CREATE TABLE atoms (
            id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL REFERENCES sources(source_id),
            channel_id TEXT DEFAULT '',
            channel_label TEXT DEFAULT '',
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            revision INTEGER NOT NULL,
            title TEXT NOT NULL,
            home TEXT NOT NULL,
            secondary_tags_json TEXT,
            statement TEXT NOT NULL,
            nuance TEXT,
            boundary TEXT NOT NULL,
            mechanism TEXT NOT NULL,
            operator_test TEXT NOT NULL,
            quote TEXT NOT NULL,
            evidence_type TEXT NOT NULL,
            speaker TEXT,
            speaker_role TEXT NOT NULL,
            caption_type TEXT,
            evidence_group TEXT,
            sequence_group_json TEXT,
            numbers_json TEXT,
            question_phrases_json TEXT,
            aliases_json TEXT,
            concepts_json TEXT,
            applicability_json TEXT,
            source_url TEXT NOT NULL,
            source_date TEXT NOT NULL,
            source_title TEXT NOT NULL,
            visual_dependency TEXT DEFAULT 'none',
            visual_anchors_json TEXT DEFAULT '[]',
            media_constraints_json TEXT DEFAULT '[]'
        );

        CREATE TABLE visual_assets (
            asset_path TEXT PRIMARY KEY,
            source_id TEXT NOT NULL REFERENCES sources(source_id),
            asset_sha256 TEXT NOT NULL,
            frame_source TEXT NOT NULL,
            timestamp_sec REAL,
            width INTEGER,
            height INTEGER,
            bytes INTEGER,
            ocr_text_hint TEXT
        );

        CREATE TABLE atom_visuals (
            visual_id INTEGER PRIMARY KEY AUTOINCREMENT,
            atom_id TEXT NOT NULL REFERENCES atoms(id) ON DELETE CASCADE,
            anchor_order INTEGER NOT NULL,
            asset_path TEXT NOT NULL,
            asset_sha256 TEXT,
            frame_source TEXT,
            timestamp_sec REAL NOT NULL,
            cue_index INTEGER,
            role TEXT NOT NULL,
            timestamp_url TEXT,
            observed_on_screen TEXT NOT NULL,
            on_screen_text TEXT,
            visual_diff_note TEXT
        );

        CREATE TABLE retired_atoms (
            id TEXT PRIMARY KEY,
            source_id TEXT,
            status TEXT NOT NULL,
            replaced_by_json TEXT,
            reason TEXT,
            original_statement TEXT,
            retired_at_revision TEXT
        );

        CREATE TABLE evidence_spans (
            span_id INTEGER PRIMARY KEY AUTOINCREMENT,
            atom_id TEXT NOT NULL REFERENCES atoms(id) ON DELETE CASCADE,
            span_order INTEGER NOT NULL,
            quote TEXT NOT NULL,
            cue_start INTEGER NOT NULL,
            cue_end INTEGER NOT NULL,
            start_sec REAL NOT NULL,
            end_sec REAL NOT NULL,
            clean_char_start INTEGER NOT NULL,
            clean_char_end INTEGER NOT NULL,
            timestamp_url TEXT NOT NULL,
            role TEXT NOT NULL
        );

        CREATE TABLE atom_facets (
            atom_id TEXT NOT NULL REFERENCES atoms(id) ON DELETE CASCADE,
            facet_key TEXT NOT NULL,
            facet_value TEXT NOT NULL,
            PRIMARY KEY (atom_id, facet_key, facet_value)
        );

        CREATE TABLE atom_links (
            from_id TEXT NOT NULL,
            to_id TEXT NOT NULL,
            relation TEXT NOT NULL,
            reason TEXT NOT NULL,
            origin TEXT NOT NULL,
            PRIMARY KEY (from_id, to_id, relation)
        );

        CREATE TABLE rejects (
            reject_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            excerpt TEXT NOT NULL,
            cue_start INTEGER,
            cue_end INTEGER
        );

        CREATE TABLE concepts (
            concept TEXT PRIMARY KEY,
            definition TEXT NOT NULL,
            aliases_json TEXT NOT NULL,
            symptom_phrases_json TEXT NOT NULL,
            confused_with_json TEXT NOT NULL,
            primary_homes_json TEXT NOT NULL,
            anchor_atom_ids_json TEXT NOT NULL
        );

        CREATE TABLE routes (
            route_id TEXT PRIMARY KEY,
            route_type TEXT NOT NULL,
            title TEXT NOT NULL,
            example_questions_json TEXT NOT NULL,
            required_facts_json TEXT NOT NULL,
            first_read_ids_json TEXT NOT NULL,
            homes_json TEXT NOT NULL,
            playbook TEXT,
            alternatives_json TEXT NOT NULL,
            related_routes_json TEXT NOT NULL
        );

        CREATE TABLE patterns (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            statement TEXT NOT NULL,
            mechanism TEXT NOT NULL,
            supporting_ids_json TEXT NOT NULL,
            limiting_ids_json TEXT NOT NULL,
            evidence_groups_json TEXT NOT NULL,
            independent_sources_count INTEGER NOT NULL,
            conditions TEXT NOT NULL,
            variations_json TEXT NOT NULL,
            operator_test TEXT NOT NULL
        );

        CREATE TABLE reconciliations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            atom_ids_json TEXT NOT NULL,
            apparent_tension TEXT NOT NULL,
            separating_condition TEXT NOT NULL,
            resolution_status TEXT NOT NULL,
            discriminating_evidence TEXT NOT NULL,
            do_not_average TEXT
        );

        CREATE INDEX idx_atoms_home_kind ON atoms(home, kind);
        CREATE INDEX idx_atoms_source ON atoms(source_id);
        CREATE INDEX idx_atoms_channel ON atoms(channel_id);
        CREATE INDEX idx_links_to ON atom_links(to_id, from_id);
        CREATE INDEX idx_facets_kv ON atom_facets(facet_key, facet_value);
        CREATE INDEX idx_atom_visuals_atom ON atom_visuals(atom_id);

        CREATE VIRTUAL TABLE atoms_fts USING fts5(
            id UNINDEXED,
            title,
            question_phrases,
            concepts,
            statement,
            mechanism,
            operator_test,
            boundary,
            nuance,
            quote,
            visual_context
        );
        """
    )

    conn.executemany(
        "INSERT INTO library_meta(key, value) VALUES (?, ?)",
        [
            ("slug", slug),
            ("build_revision", build_revision),
            ("schema_version", "1.0.0"),
            ("snapshot_window_json", json.dumps(window, ensure_ascii=False)),
        ],
    )

    for s in catalog.get("sources", []):
        conn.execute(
            """
            INSERT INTO sources(
                source_id, kind, channel_id, channel_label, title, url, published_date, series, duration_seconds,
                word_count, cue_count, local_path, cues_path, caption_type, caption_lang,
                fetch_status, gap_reason, raw_sha256, clean_sha256
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s["id"], s["kind"], s.get("channel_id", ""), s.get("channel_label", ""),
                s["title"], s["url"], s["date"], s.get("series"),
                s.get("duration_seconds"), s.get("word_count"), s.get("cue_count"),
                s.get("local_path"), s.get("cues_path"), s.get("caption_type"),
                s.get("caption_lang"), s["fetch_status"], s.get("gap_reason"),
                s.get("raw_sha256"), s.get("clean_sha256"),
            ),
        )

    # Index extracted visual assets (storyboards + keyframes) when present
    visuals_root = db_path.parent.parent / "corpus" / "visuals"
    if visuals_root.exists():
        known_sids = {s["id"] for s in catalog.get("sources", [])}
        for vdir in sorted(visuals_root.iterdir()):
            if not vdir.is_dir() or vdir.name not in known_sids:
                continue
            sid = vdir.name
            sb_idx = vdir / "storyboard_index.json"
            if sb_idx.exists():
                sb_doc = read_json(sb_idx)
                for sh in sb_doc.get("sheets", []):
                    conn.execute(
                        "INSERT OR IGNORE INTO visual_assets(asset_path, source_id, asset_sha256, frame_source, timestamp_sec, width, height, bytes, ocr_text_hint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (sh["asset_path"], sid, sh.get("asset_sha256", ""), "storyboard", sh.get("approx_start_sec"), sh.get("width"), sh.get("height"), sh.get("bytes"), ""),
                    )
            v_idx = vdir / "visual_index.json"
            if v_idx.exists():
                v_doc = read_json(v_idx)
                for kf in v_doc.get("keyframes", []):
                    conn.execute(
                        "INSERT OR IGNORE INTO visual_assets(asset_path, source_id, asset_sha256, frame_source, timestamp_sec, width, height, bytes, ocr_text_hint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (kf["asset_path"], sid, kf.get("asset_sha256", ""), kf.get("frame_source", "keyframe"), kf.get("timestamp_sec"), kf.get("width"), kf.get("height"), kf.get("bytes"), kf.get("ocr_text_hint", "")),
                    )

    for a in atoms:
        v_anchors = a.get("visual_anchors") or []
        conn.execute(
            """
            INSERT INTO atoms(
                id, source_id, channel_id, channel_label, kind, status, revision, title, home, secondary_tags_json,
                statement, nuance, boundary, mechanism, operator_test, quote, evidence_type,
                speaker, speaker_role, caption_type, evidence_group, sequence_group_json,
                numbers_json, question_phrases_json, aliases_json, concepts_json,
                applicability_json, source_url, source_date, source_title,
                visual_dependency, visual_anchors_json, media_constraints_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                a["id"], a["source_id"], a.get("channel_id", ""), a.get("channel_label", ""),
                a["kind"], a["status"], a.get("revision", 1),
                a["title"], a["home"], json.dumps(a.get("secondary_tags", []), ensure_ascii=False),
                a["statement"], a.get("nuance", ""), a["boundary"], a["mechanism"],
                a["operator_test"], a["quote"], a["evidence_type"], a.get("speaker", ""),
                a["speaker_role"], a.get("caption_type", ""), a.get("evidence_group"),
                json.dumps(a.get("sequence_group"), ensure_ascii=False) if a.get("sequence_group") else None,
                json.dumps(a.get("numbers", []), ensure_ascii=False),
                json.dumps(a.get("question_phrases", []), ensure_ascii=False),
                json.dumps(a.get("aliases", []), ensure_ascii=False),
                json.dumps(a.get("concepts", []), ensure_ascii=False),
                json.dumps(a.get("applicability", {}), ensure_ascii=False),
                a["source_url"], a["source_date"], a["source_title"],
                a.get("visual_dependency", "none"),
                json.dumps(v_anchors, ensure_ascii=False),
                json.dumps(a.get("media_constraints", []), ensure_ascii=False),
            ),
        )
        visual_ctx_parts: List[str] = []
        for va_idx, va in enumerate(v_anchors):
            conn.execute(
                """
                INSERT INTO atom_visuals(
                    atom_id, anchor_order, asset_path, asset_sha256, frame_source,
                    timestamp_sec, cue_index, role, timestamp_url, observed_on_screen,
                    on_screen_text, visual_diff_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    a["id"], va_idx, va["asset_path"], va.get("asset_sha256", ""),
                    va.get("frame_source", "keyframe"), va.get("timestamp_sec", 0.0),
                    va.get("cue_index"), va.get("role", "primary"), va.get("timestamp_url", ""),
                    va.get("observed_on_screen", ""), va.get("on_screen_text", ""),
                    va.get("visual_diff_note", ""),
                ),
            )
            # Also register derived comparison strips that weren't in visual_index.json
            conn.execute(
                "INSERT OR IGNORE INTO visual_assets(asset_path, source_id, asset_sha256, frame_source, timestamp_sec, width, height, bytes, ocr_text_hint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (va["asset_path"], a["source_id"], va.get("asset_sha256", ""), va.get("frame_source", "keyframe"), va.get("timestamp_sec"), None, None, None, va.get("on_screen_text", "")),
            )
            visual_ctx_parts.extend([
                va.get("observed_on_screen", ""),
                va.get("on_screen_text", ""),
                va.get("visual_diff_note", ""),
            ])
        for sp_idx, sp in enumerate(a.get("evidence_spans", [])):
            conn.execute(
                """
                INSERT INTO evidence_spans(
                    atom_id, span_order, quote, cue_start, cue_end, start_sec, end_sec,
                    clean_char_start, clean_char_end, timestamp_url, role
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    a["id"], sp_idx, sp["quote"], sp["cue_start"], sp["cue_end"],
                    sp["start_sec"], sp["end_sec"], sp["clean_char_start"],
                    sp["clean_char_end"], sp["timestamp_url"], sp.get("role", "primary"),
                ),
            )
        for fk, fvals in (a.get("applicability") or {}).items():
            for fv in fvals or []:
                conn.execute(
                    "INSERT OR IGNORE INTO atom_facets(atom_id, facet_key, facet_value) VALUES (?, ?, ?)",
                    (a["id"], fk, str(fv)),
                )
        conn.execute(
            """
            INSERT INTO atoms_fts(id, title, question_phrases, concepts, statement, mechanism, operator_test, boundary, nuance, quote, visual_context)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                a["id"],
                a["title"],
                " ".join(a.get("question_phrases", []) + a.get("aliases", [])),
                " ".join(a.get("concepts", []) + a.get("secondary_tags", [])),
                a["statement"],
                a["mechanism"],
                a["operator_test"],
                a["boundary"],
                a.get("nuance", ""),
                a["quote"],
                " ".join(p for p in visual_ctx_parts if p),
            ),
        )

    for r in retired:
        conn.execute(
            """
            INSERT INTO retired_atoms(id, source_id, status, replaced_by_json, reason, original_statement, retired_at_revision)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["id"], r.get("source_id", ""), r.get("status", "retired"),
                json.dumps(r.get("replaced_by", []), ensure_ascii=False),
                r.get("reason", ""), r.get("original_statement", ""), r.get("retired_at_revision", ""),
            ),
        )

    for rel in relations:
        conn.execute(
            "INSERT OR IGNORE INTO atom_links(from_id, to_id, relation, reason, origin) VALUES (?, ?, ?, ?, ?)",
            (rel["from_id"], rel["to_id"], rel["relation"], rel["reason"], rel.get("origin", "curated")),
        )

    for rej in rejects:
        conn.execute(
            "INSERT INTO rejects(source_id, reason, excerpt, cue_start, cue_end) VALUES (?, ?, ?, ?, ?)",
            (rej.get("source_id", ""), rej.get("reason", ""), rej.get("excerpt", ""), rej.get("cue_start"), rej.get("cue_end")),
        )

    for c in concepts_doc.get("concepts", []):
        conn.execute(
            """
            INSERT INTO concepts(concept, definition, aliases_json, symptom_phrases_json, confused_with_json, primary_homes_json, anchor_atom_ids_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                c["concept"], c["definition"],
                json.dumps(c.get("aliases", []), ensure_ascii=False),
                json.dumps(c.get("symptom_phrases", []), ensure_ascii=False),
                json.dumps(c.get("confused_with", []), ensure_ascii=False),
                json.dumps(c.get("primary_homes", []), ensure_ascii=False),
                json.dumps(c.get("anchor_atom_ids", []), ensure_ascii=False),
            ),
        )

    for rtype, rlist in [("symptom", routes_doc.get("symptom_routes", [])), ("task", routes_doc.get("task_routes", []))]:
        for r in rlist:
            conn.execute(
                """
                INSERT INTO routes(route_id, route_type, title, example_questions_json, required_facts_json, first_read_ids_json, homes_json, playbook, alternatives_json, related_routes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["id"], rtype, r["title"],
                    json.dumps(r.get("example_questions", []), ensure_ascii=False),
                    json.dumps(r.get("required_facts", []), ensure_ascii=False),
                    json.dumps(r.get("first_read_ids", []), ensure_ascii=False),
                    json.dumps(r.get("homes", []), ensure_ascii=False),
                    r.get("playbook"),
                    json.dumps(r.get("alternatives", []), ensure_ascii=False),
                    json.dumps(r.get("related_routes", []), ensure_ascii=False),
                ),
            )

    for pat in patterns:
        conn.execute(
            """
            INSERT INTO patterns(id, title, statement, mechanism, supporting_ids_json, limiting_ids_json, evidence_groups_json, independent_sources_count, conditions, variations_json, operator_test)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pat["id"], pat["title"], pat["statement"], pat["mechanism"],
                json.dumps(pat.get("supporting_ids", []), ensure_ascii=False),
                json.dumps(pat.get("limiting_ids", []), ensure_ascii=False),
                json.dumps(pat.get("evidence_groups", []), ensure_ascii=False),
                int(pat.get("independent_sources_count", 2)),
                pat["conditions"],
                json.dumps(pat.get("variations", []), ensure_ascii=False),
                pat["operator_test"],
            ),
        )

    for rec in recons:
        conn.execute(
            """
            INSERT INTO reconciliations(id, title, atom_ids_json, apparent_tension, separating_condition, resolution_status, discriminating_evidence, do_not_average)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec["id"], rec["title"],
                json.dumps(rec["atom_ids"], ensure_ascii=False),
                rec["apparent_tension"], rec["separating_condition"],
                rec["resolution_status"], rec["discriminating_evidence"],
                rec.get("do_not_average", ""),
            ),
        )

    conn.commit()
    conn.close()


def compile_to_staged(slug: str) -> Dict[str, Any]:
    """Validate workspace, compile canonical outputs + FTS5 DB into .build/<slug>/staged/."""
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    staged = paths["staged"]

    # Always validate extracts & cross-source graphs before compiling
    validate_workspace(slug, scope="library")

    if staged.exists():
        safe_rmtree(staged)
    staged.mkdir(parents=True, exist_ok=True)

    def _ignore_staging(dir_path: str, names: List[str]) -> Set[str]:
        ignored = copytree_ignore_icloud(dir_path, names)
        for name in names:
            if name in ("tmp_media", "tmp_sheets"):
                ignored.add(name)
        return ignored

    # Copy frozen & curated source directories cleanly into staging (excluding temp visual dirs & iCloud conflict copies)
    for rel in ["corpus", "insights/extracts", "analysis/playbooks", "analysis/fixtures", "cursor-rule", ".cursor/rules"]:
        src_d = ws / rel
        if src_d.exists():
            shutil.copytree(src_d, staged / rel, dirs_exist_ok=True, ignore=_ignore_staging)
    for rel_file in ["taxonomy/concepts.json", "taxonomy/_category_questions.json", "taxonomy/_subcat_blurbs.json", "analysis/routes.json", "analysis/intake.md", "analysis/output-template.md", "analysis/HOW-TO-RUN.md", "00-START-HERE.md", "README.md", "AGENTS.md", "CLAUDE.md", "Insights.md"]:
        sf = ws / rel_file
        if sf.exists():
            (staged / rel_file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sf, staged / rel_file)

    catalog = read_json(ws / "corpus" / "catalog.json")
    source_meta_by_id = {s["id"]: s for s in catalog.get("sources", [])}
    source_hashes = {s["id"]: s.get("clean_sha256", "") for s in catalog.get("sources", [])}

    active_atoms: List[Dict[str, Any]] = []
    retired_atoms: List[Dict[str, Any]] = read_jsonl(ws / "insights" / "retired.jsonl")
    rejects: List[Dict[str, Any]] = []
    inline_relations: List[Dict[str, Any]] = []

    extracted_sources = 0
    reviewed_sources = 0
    for ext_file in sorted((ws / "insights" / "extracts").glob("*.json")):
        ext = read_json(ext_file)
        extracted_sources += 1
        if ext.get("review_status") == "reviewed":
            reviewed_sources += 1
        sid = ext["source_id"]
        smeta = source_meta_by_id.get(sid, {})
        for r in ext.get("rejects", []):
            rejects.append({"source_id": sid, **r})
        for atom in ext.get("atoms", []):
            enriched = {
                **atom,
                "source_url": ext["source_url"],
                "source_date": ext["source_date"],
                "source_title": ext["source_title"],
                "caption_type": atom.get("caption_type") or smeta.get("caption_type") or "auto",
            }
            if smeta.get("channel_id"):
                enriched["channel_id"] = smeta["channel_id"]
            if smeta.get("channel_label"):
                enriched["channel_label"] = smeta["channel_label"]
            if atom.get("status") == "active":
                active_atoms.append(enriched)
            else:
                retired_atoms.append({
                    "id": atom["id"],
                    "source_id": sid,
                    "status": atom["status"],
                    "replaced_by": atom.get("replaced_by", []),
                    "reason": atom.get("retired_reason", "retired in extract"),
                    "original_statement": atom["statement"],
                    "retired_at_revision": atom.get("retired_at_revision", ""),
                })
            for tgt in atom.get("implements_insights", []):
                inline_relations.append({
                    "from_id": atom["id"],
                    "to_id": tgt,
                    "relation": "implements",
                    "reason": "Inline implements_insights declaration",
                    "origin": "extract",
                })
            for src_tactic in atom.get("implemented_by_tactics", []):
                inline_relations.append({
                    "from_id": src_tactic,
                    "to_id": atom["id"],
                    "relation": "implements",
                    "reason": "Inline implemented_by_tactics declaration",
                    "origin": "extract",
                })

    active_atoms.sort(key=lambda a: a["id"])
    retired_atoms.sort(key=lambda r: r["id"])
    rejects.sort(key=lambda r: (r["source_id"], r.get("reason", ""), r.get("excerpt", "")))

    # Merge & deduplicate curated + inline relations
    curated_rels = read_jsonl(ws / "insights" / "relations.jsonl")
    rel_map: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for r in inline_relations + curated_rels:
        key = (r["from_id"], r["to_id"], r["relation"])
        # Curated reason overrides generic inline placeholder
        if key not in rel_map or r.get("origin") == "curated":
            rel_map[key] = r
    merged_relations = sorted(rel_map.values(), key=lambda x: (x["from_id"], x["relation"], x["to_id"]))

    patterns = sorted(read_jsonl(ws / "insights" / "patterns.jsonl"), key=lambda x: x["id"])
    recons = sorted(read_jsonl(ws / "insights" / "reconciliation.jsonl"), key=lambda x: x["id"])
    concepts_doc = read_json(ws / "taxonomy" / "concepts.json") if (ws / "taxonomy" / "concepts.json").exists() else {"schema_version": "1.0.0", "concepts": []}
    routes_doc = read_json(ws / "analysis" / "routes.json") if (ws / "analysis" / "routes.json").exists() else {"schema_version": "1.0.0", "symptom_routes": [], "task_routes": []}
    cat_blurbs = read_json(ws / "taxonomy" / "_category_questions.json") if (ws / "taxonomy" / "_category_questions.json").exists() else {}
    sub_blurbs = read_json(ws / "taxonomy" / "_subcat_blurbs.json") if (ws / "taxonomy" / "_subcat_blurbs.json").exists() else {}

    # Preserve/update immutable ID registry inside workspace and copy to staged
    _update_id_registry(ws / "insights" / "id-registry.json", active_atoms, retired_atoms, source_hashes)
    shutil.copy2(ws / "insights" / "id-registry.json", staged / "insights" / "id-registry.json")

    write_jsonl_atomic(staged / "insights" / "atoms.jsonl", active_atoms)
    write_jsonl_atomic(staged / "insights" / "rejects.jsonl", rejects)
    write_jsonl_atomic(staged / "insights" / "retired.jsonl", retired_atoms)
    write_jsonl_atomic(staged / "insights" / "relations.jsonl", merged_relations)
    write_jsonl_atomic(staged / "insights" / "patterns.jsonl", patterns)
    write_jsonl_atomic(staged / "insights" / "reconciliation.jsonl", recons)
    atom_meta_by_id = {a["id"]: a for a in active_atoms}
    _render_reconciliation_md(staged, recons, atom_meta_by_id=atom_meta_by_id)
    _render_taxonomy(staged, active_atoms, cat_blurbs, sub_blurbs)
    route_count = _render_routers(staged, routes_doc)

    # Copy extraction log into staged
    if (ws / "insights" / "extraction-log-ten-longest.md").exists():
        shutil.copy2(ws / "insights" / "extraction-log-ten-longest.md", staged / "insights" / "extraction-log-ten-longest.md")

    # Deterministic build_revision computed from canonical published inputs (unchanged inputs -> identical revision)
    dep_hashes = {
        "atoms_jsonl": sha256_file(staged / "insights" / "atoms.jsonl"),
        "relations_jsonl": sha256_file(staged / "insights" / "relations.jsonl"),
        "patterns_jsonl": sha256_file(staged / "insights" / "patterns.jsonl"),
        "reconciliation_jsonl": sha256_file(staged / "insights" / "reconciliation.jsonl"),
        "retired_jsonl": sha256_file(staged / "insights" / "retired.jsonl"),
    }
    rev_hash = hashlib.sha256(json.dumps(dep_hashes, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    build_revision = f"{cfg['schema_version']}-{rev_hash}"

    playbooks = list((staged / "analysis" / "playbooks").glob("*.md")) if (staged / "analysis" / "playbooks").exists() else []
    sources_list = catalog.get("sources", [])
    counts = {
        "sources_discovered": len(sources_list) + len(catalog.get("excluded", [])),
        "sources_eligible": len(sources_list),
        "sources_fetched": sum(1 for s in sources_list if s.get("fetch_status") == "fetched"),
        "sources_partial": sum(1 for s in sources_list if s.get("fetch_status") == "partial"),
        "sources_gap": sum(1 for s in sources_list if s.get("fetch_status") == "gap"),
        "sources_extracted": extracted_sources,
        "sources_reviewed": reviewed_sources,
        "sources_published": reviewed_sources,
        "atoms_active": len(active_atoms),
        "atoms_retired": len(retired_atoms),
        "rejects": len(rejects),
        "relations": len(merged_relations),
        "patterns": len(patterns),
        "reconciliations": len(recons),
        "routes": route_count,
        "playbooks": len(playbooks),
        "atoms_visual_required": sum(1 for a in active_atoms if a.get("visual_dependency") == "required"),
        "visual_anchors_total": sum(len(a.get("visual_anchors") or []) for a in active_atoms),
    }

    manifest = {
        "schema_version": "1.0.0",
        "slug": slug,
        "title": cfg["title"],
        "domain_description": cfg["domain_description"],
        "build_revision": build_revision,
        "compiled_at_utc": utc_now_iso(),
        "snapshot_window": cfg["window"],
        "visual_policy": cfg.get("visual_policy", {"mode": "none"}),
        "tool_versions": {
            "builder": "1.0.0",
            "prompt_versions": cfg["prompt_versions"],
            "sqlite_version": sqlite3.sqlite_version,
        },
        "dependency_hashes": dep_hashes,
        "weak_query_tokens": cfg.get("weak_query_tokens", []),
        "facet_keys": cfg.get("facet_keys", []),
        "counts": counts,
        "release_status": "staged",
    }
    if catalog.get("channels"):
        manifest["channels"] = catalog["channels"]
    write_json_atomic(staged / "manifest.json", manifest)

    # Build fresh SQLite FTS5 index from canonical staged data
    _build_sqlite_db(
        db_path=staged / "insights" / "atoms.db",
        slug=slug,
        build_revision=build_revision,
        window=cfg["window"],
        catalog=catalog,
        atoms=active_atoms,
        retired=retired_atoms,
        relations=merged_relations,
        rejects=rejects,
        patterns=patterns,
        recons=recons,
        concepts_doc=concepts_doc,
        routes_doc=routes_doc,
    )

    # Copy standalone query_atoms.py into staged scripts/
    (staged / "scripts").mkdir(parents=True, exist_ok=True)
    q_src = BUILDER_REPO_ROOT / "templates" / "query_atoms.py"
    q_dst = staged / "scripts" / "query_atoms.py"
    shutil.copy2(q_src, q_dst)
    q_dst.chmod(0o755)

    # Strip any iCloud conflict copies / Finder metadata materialized inside staged
    purge_icloud_conflicts(staged)

    log("compile", f"Compiled staged library '{slug}' rev={build_revision} atoms={len(active_atoms)} db={staged / 'insights' / 'atoms.db'}")
    return manifest


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Compile reviewed extracts & synthesis into staged JSONL + SQLite FTS5")
    parser.add_argument("--slug", required=True)
    args = parser.parse_args(argv)
    compile_to_staged(args.slug)


if __name__ == "__main__":
    main()
