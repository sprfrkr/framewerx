#!/usr/bin/env python3
"""
Standalone read-only query tool shipped inside every generated framework library
under scripts/query_atoms.py.

Uses only Python 3 stdlib (json, sqlite3, argparse, re, pathlib) and resolves all
paths relative to its own library root. Supports:
  - get <id> ...
  - search "<plain language question>"
  - home <category/subcategory>
  - related <id>
  - evidence <id>
  - brief "<decision>"

Falls back gracefully to degraded JSONL mode if atoms.db is missing, stale, or
SQLite FTS5 is unavailable on the host Python interpreter.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

LIB_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = LIB_ROOT / "manifest.json"
DB_PATH = LIB_ROOT / "insights" / "atoms.db"
ATOMS_JSONL = LIB_ROOT / "insights" / "atoms.jsonl"
RETIRED_JSONL = LIB_ROOT / "insights" / "retired.jsonl"
RELATIONS_JSONL = LIB_ROOT / "insights" / "relations.jsonl"
RECON_JSONL = LIB_ROOT / "insights" / "reconciliation.jsonl"
ROUTES_JSON = LIB_ROOT / "analysis" / "routes.json"
CONCEPTS_JSON = LIB_ROOT / "taxonomy" / "concepts.json"

STOPWORDS = {
    "a", "about", "above", "across", "actually", "after", "again", "against",
    "all", "almost", "already", "also", "although", "always", "am", "among",
    "an", "and", "any", "are", "aren", "as", "at", "be", "because", "been",
    "before", "being", "below", "between", "both", "but", "by", "can",
    "cannot", "could", "couldn", "did", "didn", "do", "does", "doesn",
    "doing", "don", "done", "down", "during", "each", "even", "every",
    "few", "for", "from", "further", "had", "has", "have", "having", "here",
    "how", "however", "i", "if", "in", "inside", "into", "is", "isn", "it", "its",
    "just", "may", "might", "more", "most", "much", "must", "neither", "no",
    "nor", "not", "now", "of", "off", "often", "on", "once", "only", "onto",
    "or", "other", "our", "out", "over", "own", "really", "same", "should",
    "shouldn", "since", "so", "some", "still", "such", "than", "that", "the",
    "their", "them", "then", "there", "therefore", "these", "they", "this",
    "those", "though", "through", "to", "too", "under", "until", "up",
    "upon", "us", "very", "was", "wasn", "we", "were", "weren", "what",
    "when", "where", "whether", "which", "while", "who", "whom", "whose",
    "why", "will", "with", "within", "without", "won", "would", "wouldn",
    "yes", "yet", "you", "your",
}

# Domain-neutral conversational filler tokens that should not act as strong match triggers alone.
# Per-library domain noise words can be supplied via `manifest.json` -> `weak_query_tokens`.
BASE_WEAK_QUERY_TOKENS = frozenset({
    "about", "after", "all", "almost", "already", "also", "always", "another",
    "any", "around", "bad", "become", "better", "both", "build", "building",
    "called", "change", "changes", "complete", "concentrate", "conclude", "create",
    "created", "decide", "decision", "decisions", "different", "early", "effort",
    "even", "every", "everything", "example", "explain", "explains", "feel", "few", "find", "first",
    "five", "four", "get", "gets", "getting", "give", "good", "got", "help",
    "hold", "instead", "just", "keep", "keeps", "kept", "know", "less", "like",
    "little", "long", "look", "lot", "lots", "make", "makes", "making", "many",
    "more", "most", "nearly", "need", "needed", "needs", "never", "new", "next",
    "often", "one", "only", "other", "people", "person", "rather", "really",
    "require", "required", "requirement", "requirements", "requires", "requiring",
    "result", "results", "right", "say", "saying", "says", "see", "seem", "seems",
    "should", "show", "shows", "shown", "situation", "small", "some", "someone", "something", "start",
    "starting", "still", "stop", "take", "tell", "thing", "things", "three",
    "time", "times", "too", "two", "use", "used", "useful", "using", "value",
    "values", "very", "want", "wants", "way", "ways", "well", "whether",
    "without", "work", "working", "works", "wrong",
})
WEAK_QUERY_TOKENS: Set[str] = set(BASE_WEAK_QUERY_TOKENS)

_IDF_CACHE: Dict[str, Tuple[Dict[str, float], float]] = {}

# Symmetric UK/US spelling normalization so en-GB transcripts match US queries cleanly
SPELL_VARIANTS: Dict[str, str] = {
    "colour": "color", "colours": "colors", "coloured": "colored", "colouring": "coloring",
    "grey": "gray", "greys": "grays",
    "centre": "center", "centres": "centers", "centred": "centered", "centring": "centering",
    "organise": "organize", "organises": "organizes", "organised": "organized", "organising": "organizing", "organisation": "organization",
    "favour": "favor", "favours": "favors", "favoured": "favored", "favourite": "favorite",
    "behaviour": "behavior", "behaviours": "behaviors",
    "visualise": "visualize", "visualised": "visualized", "visualising": "visualizing",
    "emphasise": "emphasize", "emphasised": "emphasized", "emphasising": "emphasizing",
    "minimise": "minimize", "minimised": "minimized", "minimising": "minimizing",
    "maximise": "maximize", "maximised": "maximized", "maximising": "maximizing",
    "analyse": "analyze", "analysed": "analyzed", "analysing": "analyzing",
    "recognise": "recognize", "recognised": "recognized", "recognising": "recognizing",
    "customise": "customize", "customised": "customized", "customising": "customizing",
    "prioritise": "prioritize", "prioritised": "prioritized", "prioritising": "prioritizing",
    "harmonise": "harmonize", "harmonised": "harmonized",
    "neutralise": "neutralize", "stylised": "stylized", "stylise": "stylize",
    "utilize": "use", "utilise": "use",
    "catalogue": "catalog", "programme": "program", "labelled": "labeled", "labelling": "labeling",
    "typography": "typography", "typeface": "typeface",
    "whitespace": "whitespace",
}
REVERSE_SPELL_VARIANTS: Dict[str, List[str]] = {}
for _uk, _us in SPELL_VARIANTS.items():
    if _uk != _us:
        REVERSE_SPELL_VARIANTS.setdefault(_us, []).append(_uk)
        REVERSE_SPELL_VARIANTS.setdefault(_uk, []).append(_us)


def load_manifest() -> Dict[str, Any]:
    """Load manifest.json from this library root and apply per-library weak_query_tokens."""
    if not MANIFEST_PATH.exists():
        manifest = {"slug": LIB_ROOT.name, "build_revision": "unknown", "release_status": "unknown"}
    else:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    # Merge optional library-specific weak tokens without mutating the generic base set.
    extra = [str(t).strip().lower() for t in (manifest.get("weak_query_tokens") or []) if str(t).strip()]
    WEAK_QUERY_TOKENS.clear()
    WEAK_QUERY_TOKENS.update(BASE_WEAK_QUERY_TOKENS)
    WEAK_QUERY_TOKENS.update(extra)
    WEAK_STEMS.clear()
    WEAK_STEMS.update(stem_token(w) for w in WEAK_QUERY_TOKENS)
    return manifest


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Read UTF-8 JSONL lines safely."""
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            out.append(json.loads(s))
    return out


def open_readonly_db(manifest: Dict[str, Any]) -> Tuple[Optional[sqlite3.Connection], str, List[str]]:
    """
    Attempt to open insights/atoms.db read-only and verify FTS5 + revision parity.
    Returns (connection_or_none, mode_name, warnings).
    """
    warnings: List[str] = []
    if not DB_PATH.exists():
        warnings.append("atoms.db missing; using degraded JSONL retrieval mode.")
        return None, "degraded_jsonl", warnings

    conn: Optional[sqlite3.Connection] = None
    last_exc: Optional[Exception] = None
    # Try standard ?mode=ro, then immutable=1 for read-only mounted filesystems
    for uri in (f"file:{DB_PATH}?mode=ro", f"file:{DB_PATH}?mode=ro&immutable=1"):
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=5.0)
            conn.row_factory = sqlite3.Row
            # Test FTS5 query availability on this Python interpreter
            conn.execute("SELECT count(*) FROM atoms_fts").fetchone()
            break
        except Exception as exc:
            last_exc = exc
            if conn is not None:
                conn.close()
                conn = None

    if conn is None:
        warnings.append(f"SQLite FTS5 unavailable ({last_exc}); using degraded JSONL retrieval mode.")
        return None, "degraded_jsonl", warnings

    try:
        row = conn.execute("SELECT value FROM library_meta WHERE key = 'build_revision'").fetchone()
        db_rev = row["value"] if row else None
        man_rev = manifest.get("build_revision")
        if man_rev and db_rev and db_rev != man_rev:
            conn.close()
            warnings.append(
                f"atoms.db revision ({db_rev}) is stale vs manifest ({man_rev}); using degraded JSONL retrieval mode."
            )
            return None, "degraded_jsonl", warnings
    except Exception as exc:
        conn.close()
        warnings.append(f"Failed verifying DB metadata ({exc}); using degraded JSONL mode.")
        return None, "degraded_jsonl", warnings

    return conn, "sqlite_fts5", warnings


def normalize_tokens(text: str) -> List[str]:
    """Extract alphanumeric search terms from plain-language questions, normalizing UK/US spelling and dropping stopwords."""
    raw = re.findall(r"[a-zA-Z0-9]+", text.lower())
    out: List[str] = []
    for t in raw:
        canon = SPELL_VARIANTS.get(t, t)
        if len(canon) >= 2 and canon not in STOPWORDS:
            out.append(canon)
    return out


def stem_token(tok: str) -> str:
    """Apply clean Porter-lite inflection and nominalization stripping without mangling short roots."""
    if len(tok) <= 3:
        return tok
    if tok.endswith(("izations", "isations")) and len(tok) >= 10:
        return tok[:-7] + "iz"
    if tok.endswith(("ization", "isation")) and len(tok) >= 9:
        return tok[:-6] + "iz"
    if tok.endswith(("ations", "itions")) and len(tok) >= 9:
        root = tok[:-6]
        return root if len(root) >= 4 else tok[:-4]
    if tok.endswith(("ation", "ition")) and len(tok) >= 8:
        root = tok[:-5]
        return root if len(root) >= 4 else tok[:-3]
    if tok.endswith("ities") and len(tok) >= 9:
        return tok[:-5]
    if tok.endswith("ity") and len(tok) >= 7:
        return tok[:-3]
    if tok.endswith("ies") and len(tok) >= 5:
        return tok[:-3] + "y"
    if tok.endswith("ied") and len(tok) >= 5:
        return tok[:-3] + "y"
    if tok.endswith("ing") and len(tok) >= 6:
        tok = tok[:-3]
    elif tok.endswith("ed") and len(tok) >= 5:
        tok = tok[:-2]
    elif tok.endswith(("ches", "shes", "xes", "zes", "ses")) and len(tok) >= 5:
        tok = tok[:-2]
    elif tok.endswith("s") and not tok.endswith(("ss", "us", "is")) and len(tok) >= 4:
        tok = tok[:-1]

    if tok.endswith("ly") and len(tok) >= 6:
        tok = tok[:-2]
    if tok.endswith(("ivate", "idate", "ulate", "icate")) and len(tok) >= 8:
        tok = tok[:-3]
    elif tok.endswith("e") and not tok.endswith(("ee", "ie", "ue")) and len(tok) >= 5:
        tok = tok[:-1]
    return tok


WEAK_STEMS = {stem_token(w) for w in WEAK_QUERY_TOKENS}


def _strong_stems(text: str) -> Set[str]:
    """Return stemmed non-filler tokens suitable for high-signal phrase & route matching."""
    return {
        st
        for t in normalize_tokens(text)
        for st in (stem_token(t),)
        if t not in WEAK_QUERY_TOKENS and st not in WEAK_STEMS
    }


def _get_corpus_idf(
    manifest: Dict[str, Any],
    conn: Optional[sqlite3.Connection],
    fallback: Optional[Dict[str, Any]],
) -> Tuple[Dict[str, float], float]:
    """Compute and cache collection IDF over active atoms to downweight generic terms."""
    rev = f"{manifest.get('slug', '')}:{manifest.get('build_revision', '')}"
    if rev in _IDF_CACHE:
        return _IDF_CACHE[rev]

    df: Dict[str, int] = {}
    n_docs = 0
    if conn is not None:
        rows = conn.execute(
            "SELECT title, statement, mechanism, concepts_json, question_phrases_json FROM atoms WHERE status = 'active'"
        ).fetchall()
        n_docs = len(rows)
        for r in rows:
            txt = " ".join([
                r["title"] or "",
                r["statement"] or "",
                r["mechanism"] or "",
                r["concepts_json"] or "",
                r["question_phrases_json"] or "",
            ])
            for s in {stem_token(t) for t in normalize_tokens(txt)}:
                df[s] = df.get(s, 0) + 1
    else:
        assert fallback is not None
        active = [a for a in fallback["atoms"] if a.get("status") == "active"]
        n_docs = len(active)
        for a in active:
            txt = " ".join([
                a.get("title", ""),
                a.get("statement", ""),
                a.get("mechanism", ""),
                " ".join(a.get("concepts", [])),
                " ".join(a.get("question_phrases", [])),
            ])
            for s in {stem_token(t) for t in normalize_tokens(txt)}:
                df[s] = df.get(s, 0) + 1

    default_idf = math.log((n_docs + 1.0) / 1.0) if n_docs > 0 else 1.0
    idf_map = {s: math.log((n_docs + 1.0) / (cnt + 1.0)) + 0.5 for s, cnt in df.items()}
    _IDF_CACHE[rev] = (idf_map, default_idf + 0.5)
    return _IDF_CACHE[rev]


def parse_qualified_id(raw_id: str, expected_slug: str) -> Tuple[str, Optional[str]]:
    """
    Resolve bare (<id>) or namespaced (<slug>:<id>) IDs.
    Returns (local_id, error_message_if_wrong_slug).
    """
    if ":" in raw_id:
        ns, local = raw_id.split(":", 1)
        if ns != expected_slug:
            return local, f"Namespace mismatch: requested '{ns}:{local}' from library '{expected_slug}'."
        return local, None
    return raw_id, None


def _format_atom_compact(atom: Dict[str, Any], slug: str, explain: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return the standardized compact hit shape required by the consumer contract."""
    spans = atom.get("evidence_spans") or []
    first_span = spans[0] if spans else {}
    return {
        "qualified_id": f"{slug}:{atom['id']}",
        "id": atom["id"],
        "title": atom.get("title", ""),
        "kind": atom.get("kind", ""),
        "home": atom.get("home", ""),
        "status": atom.get("status", "active"),
        "statement": atom.get("statement", ""),
        "boundary": atom.get("boundary", ""),
        "operator_test": atom.get("operator_test", ""),
        "applicability": atom.get("applicability", {}),
        "evidence_type": atom.get("evidence_type", ""),
        "speaker_role": atom.get("speaker_role", "unknown"),
        "evidence_locator": {
            "source_id": atom.get("source_id", ""),
            "source_title": atom.get("source_title", ""),
            "source_date": atom.get("source_date", ""),
            **({"channel_id": atom["channel_id"]} if atom.get("channel_id") else {}),
            **({"channel_label": atom["channel_label"]} if atom.get("channel_label") else {}),
            "timestamp_url": first_span.get("timestamp_url", atom.get("source_url", "")),
            "start_sec": first_span.get("start_sec"),
            "end_sec": first_span.get("end_sec"),
        },
        **(
            {
                "visual_dependency": atom.get("visual_dependency", "none"),
                "visual_anchors": [
                    {
                        "role": va.get("role"),
                        "asset_path": va.get("asset_path"),
                        "timestamp_sec": va.get("timestamp_sec"),
                        "timestamp_url": va.get("timestamp_url"),
                        "observed_on_screen": va.get("observed_on_screen"),
                        **({"on_screen_text": va["on_screen_text"]} if va.get("on_screen_text") else {}),
                        **({"visual_diff_note": va["visual_diff_note"]} if va.get("visual_diff_note") else {}),
                    }
                    for va in (atom.get("visual_anchors") or [])
                ],
                "media_constraints": atom.get("media_constraints", []),
            }
            if (atom.get("visual_anchors") or atom.get("visual_dependency") not in (None, "none") or atom.get("media_constraints"))
            else {}
        ),
        "conflict_ids": atom.get("conflict_ids", []),
        **({"explain": explain} if explain is not None else {}),
    }


def _load_fallback_data() -> Dict[str, Any]:
    """Load canonical JSON/JSONL files when operating in degraded JSONL mode or for routes/concepts."""
    atoms = read_jsonl(ATOMS_JSONL)
    retired = read_jsonl(RETIRED_JSONL)
    relations = read_jsonl(RELATIONS_JSONL)
    recons = read_jsonl(RECON_JSONL)
    routes = json.loads(ROUTES_JSON.read_text(encoding="utf-8")) if ROUTES_JSON.exists() else {"symptom_routes": [], "task_routes": []}
    concepts = json.loads(CONCEPTS_JSON.read_text(encoding="utf-8")) if CONCEPTS_JSON.exists() else {"concepts": []}
    return {
        "atoms": atoms,
        "by_id": {a["id"]: a for a in atoms},
        "retired_by_id": {r["id"]: r for r in retired},
        "relations": relations,
        "recons": recons,
        "routes": routes,
        "concepts": concepts,
    }


def _conflicts_for_id(conn: Optional[sqlite3.Connection], atom_id: str, fallback: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Fetch all reconciliation collisions touching atom_id, enriching channel participants when present."""
    if conn is not None:
        atom_cols = {r["name"] for r in conn.execute("PRAGMA table_info(atoms)").fetchall()}
        has_ch = "channel_label" in atom_cols
        rows = conn.execute("SELECT * FROM reconciliations").fetchall()
        out = []
        for r in rows:
            aids = json.loads(r["atom_ids_json"])
            if atom_id in aids:
                rec_obj: Dict[str, Any] = {
                    "id": r["id"],
                    "title": r["title"],
                    "atom_ids": aids,
                    "apparent_tension": r["apparent_tension"],
                    "separating_condition": r["separating_condition"],
                    "resolution_status": r["resolution_status"],
                    "discriminating_evidence": r["discriminating_evidence"],
                    "do_not_average": r["do_not_average"],
                }
                if has_ch and aids:
                    placeholders = ",".join("?" for _ in aids)
                    p_rows = conn.execute(
                        f"SELECT id, channel_label, source_title FROM atoms WHERE id IN ({placeholders})",
                        tuple(aids),
                    ).fetchall()
                    p_map = {pr["id"]: pr for pr in p_rows}
                    participants = [
                        {
                            "id": aid,
                            "channel_label": (p_map[aid]["channel_label"] if aid in p_map else "") or "",
                            "source_title": (p_map[aid]["source_title"] if aid in p_map else "") or "",
                        }
                        for aid in aids
                    ]
                    if any(p["channel_label"] for p in participants):
                        rec_obj["participants"] = participants
                out.append(rec_obj)
        return out
    assert fallback is not None
    out_fb: List[Dict[str, Any]] = []
    for rec in fallback["recons"]:
        aids = rec.get("atom_ids", [])
        if atom_id in aids:
            rec_obj = dict(rec)
            participants = [
                {
                    "id": aid,
                    "channel_label": fallback["by_id"].get(aid, {}).get("channel_label", ""),
                    "source_title": fallback["by_id"].get(aid, {}).get("source_title", ""),
                }
                for aid in aids
            ]
            if any(p["channel_label"] for p in participants):
                rec_obj["participants"] = participants
            out_fb.append(rec_obj)
    return out_fb


def _relations_for_id(conn: Optional[sqlite3.Connection], atom_id: str, fallback: Optional[Dict[str, Any]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Return both outgoing and incoming typed relationships for bidirectional discovery."""
    outgoing: List[Dict[str, Any]] = []
    incoming: List[Dict[str, Any]] = []
    if conn is not None:
        for r in conn.execute("SELECT * FROM atom_links WHERE from_id = ? ORDER BY relation, to_id", (atom_id,)).fetchall():
            outgoing.append({"from_id": r["from_id"], "to_id": r["to_id"], "relation": r["relation"], "reason": r["reason"], "direction": "outgoing"})
        for r in conn.execute("SELECT * FROM atom_links WHERE to_id = ? ORDER BY relation, from_id", (atom_id,)).fetchall():
            incoming.append({"from_id": r["from_id"], "to_id": r["to_id"], "relation": r["relation"], "reason": r["reason"], "direction": "incoming"})
    else:
        assert fallback is not None
        for rel in fallback["relations"]:
            if rel["from_id"] == atom_id:
                outgoing.append({**rel, "direction": "outgoing"})
            if rel["to_id"] == atom_id:
                incoming.append({**rel, "direction": "incoming"})
    return {"outgoing": outgoing, "incoming": incoming}


def _row_to_atom(conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
    """Convert a SQLite atoms row plus its evidence_spans and conflict IDs into a dict."""
    spans = [
        dict(s)
        for s in conn.execute(
            "SELECT quote, cue_start, cue_end, start_sec, end_sec, clean_char_start, clean_char_end, timestamp_url, role "
            "FROM evidence_spans WHERE atom_id = ? ORDER BY span_order",
            (row["id"],),
        ).fetchall()
    ]
    recons = _conflicts_for_id(conn, row["id"])
    row_keys = set(row.keys())
    return {
        "id": row["id"],
        "source_id": row["source_id"],
        "kind": row["kind"],
        "status": row["status"],
        "revision": row["revision"],
        "title": row["title"],
        "home": row["home"],
        "secondary_tags": json.loads(row["secondary_tags_json"] or "[]"),
        "statement": row["statement"],
        "nuance": row["nuance"],
        "boundary": row["boundary"],
        "mechanism": row["mechanism"],
        "operator_test": row["operator_test"],
        "quote": row["quote"],
        "evidence_type": row["evidence_type"],
        "speaker": row["speaker"],
        "speaker_role": row["speaker_role"],
        "caption_type": row["caption_type"],
        "evidence_group": row["evidence_group"],
        "sequence_group": json.loads(row["sequence_group_json"]) if row["sequence_group_json"] else None,
        "numbers": json.loads(row["numbers_json"] or "[]"),
        "question_phrases": json.loads(row["question_phrases_json"] or "[]"),
        "aliases": json.loads(row["aliases_json"] or "[]"),
        "concepts": json.loads(row["concepts_json"] or "[]"),
        "applicability": json.loads(row["applicability_json"] or "{}"),
        "source_url": row["source_url"],
        "source_date": row["source_date"],
        "source_title": row["source_title"],
        "channel_id": row["channel_id"] if "channel_id" in row_keys else "",
        "channel_label": row["channel_label"] if "channel_label" in row_keys else "",
        "visual_dependency": row["visual_dependency"] if "visual_dependency" in row_keys else "none",
        "visual_anchors": json.loads(row["visual_anchors_json"] or "[]") if "visual_anchors_json" in row_keys else [],
        "media_constraints": json.loads(row["media_constraints_json"] or "[]") if "media_constraints_json" in row_keys else [],
        "evidence_spans": spans,
        "conflict_ids": [c["id"] for c in recons],
    }


def cmd_get(manifest: Dict[str, Any], conn: Optional[sqlite3.Connection], mode: str, warnings: List[str], args: argparse.Namespace) -> Dict[str, Any]:
    """Exact lookup for one or more active or retired atom IDs."""
    slug = manifest["slug"]
    fallback = _load_fallback_data() if conn is None else None
    results: List[Dict[str, Any]] = []
    missing: List[str] = []

    for raw_id in args.ids:
        local_id, err = parse_qualified_id(raw_id, slug)
        if err:
            warnings.append(err)
            missing.append(raw_id)
            continue

        if conn is not None:
            row = conn.execute("SELECT * FROM atoms WHERE id = ?", (local_id,)).fetchone()
            if row is not None:
                atom = _row_to_atom(conn, row)
                item = _format_atom_compact(atom, slug)
                if args.full:
                    item.update({
                        "nuance": atom["nuance"],
                        "mechanism": atom["mechanism"],
                        "quote": atom["quote"],
                        "evidence_spans": atom["evidence_spans"],
                        "numbers": atom["numbers"],
                        "concepts": atom["concepts"],
                        "evidence_group": atom["evidence_group"],
                        "sequence_group": atom["sequence_group"],
                        "relations": _relations_for_id(conn, local_id),
                        "reconciliations": _conflicts_for_id(conn, local_id),
                    })
                results.append(item)
                continue
            ret = conn.execute("SELECT * FROM retired_atoms WHERE id = ?", (local_id,)).fetchone()
            if ret is not None:
                results.append({
                    "qualified_id": f"{slug}:{ret['id']}",
                    "id": ret["id"],
                    "status": ret["status"],
                    "replaced_by": json.loads(ret["replaced_by_json"] or "[]"),
                    "reason": ret["reason"],
                    "original_statement": ret["original_statement"],
                    "retired_at_revision": ret["retired_at_revision"],
                })
                continue
            missing.append(raw_id)
        else:
            assert fallback is not None
            atom = fallback["by_id"].get(local_id)
            if atom:
                recons = _conflicts_for_id(None, local_id, fallback)
                atom_copy = {**atom, "conflict_ids": [c["id"] for c in recons]}
                item = _format_atom_compact(atom_copy, slug)
                if args.full:
                    item.update({
                        "nuance": atom.get("nuance"),
                        "mechanism": atom.get("mechanism"),
                        "quote": atom.get("quote"),
                        "evidence_spans": atom.get("evidence_spans", []),
                        "relations": _relations_for_id(None, local_id, fallback),
                        "reconciliations": recons,
                    })
                results.append(item)
            elif local_id in fallback["retired_by_id"]:
                ret = fallback["retired_by_id"][local_id]
                results.append({"qualified_id": f"{slug}:{ret['id']}", **ret})
            else:
                missing.append(raw_id)

    if missing:
        warnings.append(f"Not found: {', '.join(missing)}")
    return {
        "slug": slug,
        "build_revision": manifest.get("build_revision"),
        "operation": "get",
        "retrieval_mode": mode,
        "applied_filters": {"ids": args.ids, "full": args.full},
        "results": results,
        "warnings": warnings,
        "next_cursor": None,
    }


def _expand_concepts_and_routes(
    query: str,
    conn: Optional[sqlite3.Connection],
    fallback: Optional[Dict[str, Any]],
    idf_map: Dict[str, float],
    default_idf: float,
) -> Tuple[List[str], Dict[str, float], Dict[str, float], List[Dict[str, Any]], List[str]]:
    """
    Match plain-language query tokens across concept clusters and route prompts
    using collection-IDF weighting on strong (non-filler) stems so generic terms never misfire.
    """
    q_low = query.lower()
    q_strong = _strong_stems(query)
    expanded_terms: List[str] = []
    boosts: Dict[str, float] = {}
    home_boosts: Dict[str, float] = {}
    matched_routes: List[Dict[str, Any]] = []
    explain_notes: List[str] = []

    if conn is not None:
        concept_rows = [dict(r) for r in conn.execute("SELECT * FROM concepts").fetchall()]
        route_rows = [dict(r) for r in conn.execute("SELECT * FROM routes").fetchall()]
    else:
        assert fallback is not None
        concept_rows = [
            {
                "concept": c["concept"],
                "definition": c.get("definition", ""),
                "aliases_json": json.dumps(c.get("aliases", [])),
                "symptom_phrases_json": json.dumps(c.get("symptom_phrases", [])),
                "confused_with_json": json.dumps(c.get("confused_with", [])),
                "primary_homes_json": json.dumps(c.get("primary_homes", [])),
                "anchor_atom_ids_json": json.dumps(c.get("anchor_atom_ids", [])),
            }
            for c in fallback["concepts"].get("concepts", [])
        ]
        route_rows = [
            {
                "route_id": r["id"],
                "route_type": "symptom",
                "title": r["title"],
                "example_questions_json": json.dumps(r.get("example_questions", [])),
                "required_facts_json": json.dumps(r.get("required_facts", [])),
                "first_read_ids_json": json.dumps(r.get("first_read_ids", [])),
                "homes_json": json.dumps(r.get("homes", [])),
                "playbook": r.get("playbook"),
                "alternatives_json": json.dumps(r.get("alternatives", [])),
                "related_routes_json": json.dumps(r.get("related_routes", [])),
            }
            for r in fallback["routes"].get("symptom_routes", [])
        ] + [
            {
                "route_id": r["id"],
                "route_type": "task",
                "title": r["title"],
                "example_questions_json": json.dumps(r.get("example_questions", [])),
                "required_facts_json": json.dumps(r.get("required_facts", [])),
                "first_read_ids_json": json.dumps(r.get("first_read_ids", [])),
                "homes_json": json.dumps(r.get("homes", [])),
                "playbook": r.get("playbook"),
                "alternatives_json": json.dumps(r.get("alternatives", [])),
                "related_routes_json": json.dumps(r.get("related_routes", [])),
            }
            for r in fallback["routes"].get("task_routes", [])
        ]

    # Score each concept using exact word-bound alias hits + IDF-gated phrase/cluster overlap
    scored_concepts: List[Tuple[float, bool, Dict[str, Any]]] = []
    for c in concept_rows:
        cname = c["concept"]
        cdef = c.get("definition", "")
        aliases = json.loads(c["aliases_json"])
        symptoms = json.loads(c["symptom_phrases_json"])
        confused_items = json.loads(c.get("confused_with_json", "[]"))
        confused_text = " ".join(
            f"{item.get('term', '')} {item.get('distinction', '')}"
            for item in confused_items
            if isinstance(item, dict)
        )

        exact_hit = any(
            bool(re.search(r"\b" + re.escape(p.lower()) + r"\b", q_low))
            for p in [cname] + aliases
            if _strong_stems(p) and (len(p) >= 3)
        )

        best_phrase_idf = 0.0
        best_phrase_hits = 0
        for phrase in [cname] + aliases + symptoms:
            p_strong = _strong_stems(phrase)
            if not p_strong:
                continue
            hits = q_strong & p_strong
            if not hits:
                continue
            h_idf = sum(idf_map.get(s, default_idf) for s in hits)
            if h_idf > best_phrase_idf:
                best_phrase_idf = h_idf
                best_phrase_hits = len(hits)

        cluster_strong = _strong_stems(" ".join([cname, cdef, confused_text] + aliases + symptoms))
        c_hits = q_strong & cluster_strong
        c_idf = sum(idf_map.get(s, default_idf) for s in c_hits)

        # Require word-bound exact match, strong single-phrase match (>=2 stems in one alias/symptom),
        # or high-confidence cluster match (>=3 stems across definition/confused_with) so two scattered
        # generic words cannot cross-fire an unrelated concept.
        if exact_hit or (best_phrase_hits >= 2 and best_phrase_idf >= 4.0) or (len(c_hits) >= 3 and c_idf >= 8.5):
            norm_cluster = c_idf / max(1.0, len(cluster_strong) ** 0.25)
            total_c_score = (4.5 if exact_hit else 0.0) + max(best_phrase_idf, norm_cluster)
            scored_concepts.append((total_c_score, exact_hit, c))

    scored_concepts.sort(key=lambda x: (-x[0], x[2]["concept"]))
    for idx_c, (cscore, exact_hit, c) in enumerate(scored_concepts[:2]):
        cname = c["concept"]
        anchors = json.loads(c["anchor_atom_ids_json"])
        p_homes = json.loads(c.get("primary_homes_json", "[]"))
        # Expand only clean strong tokens from the top matched concepts
        for t in normalize_tokens(cname):
            if t not in WEAK_QUERY_TOKENS and t not in expanded_terms:
                expanded_terms.append(t)
        explain_notes.append(f"concept:{cname}")
        anchor_bonus = (5.5 if exact_hit else 3.5) * (1.0 if idx_c == 0 else 0.7)
        for aid in anchors:
            boosts[aid] = boosts.get(aid, 0.0) + anchor_bonus
        for h in p_homes:
            home_boosts[h] = max(home_boosts.get(h, 0.0), 1.5 if idx_c == 0 else 0.8)

    # Score each route by best individual prompt + full prompt-cluster IDF overlap.
    # Exclude ultra-common corpus stems (idf < 1.25) from hit counts so generic domain
    # words cannot pair with one stray noun to hijack an unrelated route.
    scored_routes: List[Tuple[float, Dict[str, Any]]] = []
    for r in route_rows:
        prompts = [r["title"]] + json.loads(r["example_questions_json"])
        best_p_idf = 0.0
        best_p_hits = 0
        best_p_dist = 0
        for prompt in prompts:
            r_strong = _strong_stems(prompt)
            if not r_strong:
                continue
            hits = q_strong & r_strong
            if not hits:
                continue
            dist_hits = {s for s in hits if idf_map.get(s, default_idf) >= 1.25}
            p_idf = sum(idf_map.get(s, default_idf) for s in hits)
            if p_idf > best_p_idf:
                best_p_idf = p_idf
                best_p_hits = len(hits)
                best_p_dist = len(dist_hits)

        r_cluster = _strong_stems(" ".join(prompts))
        r_hits = q_strong & r_cluster
        r_dist = {s for s in r_hits if idf_map.get(s, default_idf) >= 1.25}
        r_idf = sum(idf_map.get(s, default_idf) for s in r_hits)
        min_req = 1 if len(q_strong) <= 2 else (3 if len(q_strong) >= 7 else 2)
        cluster_idf_floor = 6.5 if len(q_strong) >= 6 else 5.5
        best_p_ok = (best_p_dist >= min_req and best_p_idf >= 5.0) or (
            len(q_strong) >= 7 and best_p_dist >= 2 and (best_p_dist / len(q_strong)) >= 0.35 and best_p_idf >= 6.5
        )
        cluster_ok = len(r_dist) >= min_req and r_idf >= cluster_idf_floor

        if cluster_ok or best_p_ok:
            rscore = (best_p_idf * 0.6 + r_idf * 0.6) / (max(1.0, len(q_strong)) ** 0.3)
            scored_routes.append((rscore, r))

    scored_routes.sort(key=lambda x: (-x[0], x[1]["route_id"]))
    for idx_r, (score, r) in enumerate(scored_routes[:2]):
        first_ids = json.loads(r["first_read_ids_json"])
        r_homes = json.loads(r["homes_json"])
        matched_routes.append({
            "route_id": r["route_id"],
            "route_type": r["route_type"],
            "title": r["title"],
            "homes": r_homes,
            "playbook": r["playbook"],
            "required_facts": json.loads(r["required_facts_json"]),
            "first_read_ids": first_ids,
            "alternatives": json.loads(r["alternatives_json"]),
            "related_routes": json.loads(r["related_routes_json"]),
            "score": round(score, 3),
        })
        explain_notes.append(f"route:{r['route_id']}")
        scale = 1.0 if idx_r == 0 else 0.65
        for idx, aid in enumerate(first_ids):
            boosts[aid] = boosts.get(aid, 0.0) + max(2.0, (5.5 - 0.5 * idx) * scale)
        for h in r_homes:
            home_boosts[h] = max(home_boosts.get(h, 0.0), 1.5 * scale)

    return expanded_terms[:6], boosts, home_boosts, matched_routes, explain_notes


def _run_search_core(
    manifest: Dict[str, Any],
    conn: Optional[sqlite3.Connection],
    mode: str,
    warnings: List[str],
    query: str,
    kind: Optional[str] = None,
    home: Optional[str] = None,
    stage: Optional[str] = None,
    motion: Optional[str] = None,
    funding: Optional[str] = None,
    source_id: Optional[str] = None,
    channel: Optional[str] = None,
    fts_raw: bool = False,
    limit: int = 5,
    offset: int = 0,
    explain: bool = False,
) -> Dict[str, Any]:
    """IDF-weighted coverage + compressed FTS5 + route/concept boost search with mechanism deduplication."""
    slug = manifest["slug"]
    fallback = _load_fallback_data() if conn is None else None
    base_tokens = normalize_tokens(query)
    idf_map, default_idf = _get_corpus_idf(manifest, conn, fallback)
    expanded_terms, boosts, home_boosts, matched_routes, route_notes = _expand_concepts_and_routes(
        query, conn, fallback, idf_map, default_idf
    )

    if not query.strip() or (not fts_raw and not base_tokens and not boosts):
        return {
            "slug": slug,
            "build_revision": manifest.get("build_revision"),
            "operation": "search",
            "retrieval_mode": mode,
            "applied_filters": {"query": query, "limit": limit, "offset": offset},
            "results": [],
            "matched_routes": [],
            "warnings": warnings + ["Empty or non-lexical query; no matches evaluated."],
            "next_cursor": None,
        }

    candidates: Dict[str, Dict[str, Any]] = {}
    if conn is not None:
        if fts_raw:
            fts_expr = query
        else:
            all_terms = []
            seen_t: Set[str] = set()
            ordered_q = [t for t in base_tokens if t not in WEAK_QUERY_TOKENS] + [
                t for t in base_tokens if t in WEAK_QUERY_TOKENS
            ] + expanded_terms
            for t in ordered_q:
                st = stem_token(t)
                variants = [t, st] + REVERSE_SPELL_VARIANTS.get(t, [])
                for tok in variants:
                    if tok not in seen_t:
                        seen_t.add(tok)
                        all_terms.append(f'"{tok}"*' if len(tok) >= 4 else f'"{tok}"')
            fts_expr = " OR ".join(all_terms)

        if fts_expr:
            fts_cols = [r["name"] for r in conn.execute("PRAGMA table_info(atoms_fts)").fetchall()]
            if "visual_context" in fts_cols:
                bm25_weights = "0.0, 4.0, 4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.2, 0.4, 2.2"
            else:
                bm25_weights = "0.0, 4.0, 4.0, 3.5, 3.0, 2.5, 2.0, 1.5, 1.2, 0.4"
            sql = (
                f"SELECT a.*, (-bm25(atoms_fts, {bm25_weights})) AS fts_score "
                "FROM atoms_fts JOIN atoms a ON atoms_fts.id = a.id "
                "WHERE atoms_fts MATCH ? AND a.status = 'active' "
                "ORDER BY fts_score DESC, a.id ASC LIMIT 2000"
            )
            try:
                for row in conn.execute(sql, (fts_expr,)).fetchall():
                    atom = _row_to_atom(conn, row)
                    raw_bm25 = max(0.0, float(row["fts_score"]))
                    candidates[atom["id"]] = {
                        "atom": atom,
                        "fts_score": min(10.0, math.log1p(raw_bm25) * 2.5),
                        "route_boost": boosts.get(atom["id"], 0.0),
                    }
            except sqlite3.OperationalError as exc:
                warnings.append(f"FTS5 query failed ({exc}); check --fts-raw syntax.")

        # Ensure high-value route/concept anchor atoms aren't dropped if lexical phrasing differs
        for aid, bscore in boosts.items():
            if aid not in candidates:
                row = conn.execute("SELECT * FROM atoms WHERE id = ? AND status = 'active'", (aid,)).fetchone()
                if row is not None:
                    atom = _row_to_atom(conn, row)
                    candidates[aid] = {"atom": atom, "fts_score": 0.0, "route_boost": bscore}
    else:
        assert fallback is not None
        search_stems = {stem_token(t) for t in base_tokens + expanded_terms}
        for atom in fallback["atoms"]:
            if atom.get("status") != "active":
                continue
            high_stems = {
                stem_token(t)
                for t in normalize_tokens(" ".join([
                    atom.get("title", ""),
                    " ".join(atom.get("question_phrases", [])),
                    " ".join(atom.get("concepts", [])),
                    atom.get("statement", ""),
                    atom.get("mechanism", ""),
                ]))
            }
            low_stems = {
                stem_token(t)
                for t in normalize_tokens(atom.get("boundary", "") + " " + atom.get("quote", ""))
            }
            high_hits = sum(idf_map.get(s, default_idf) for s in (search_stems & high_stems))
            low_hits = sum(idf_map.get(s, default_idf) for s in (search_stems & low_stems))
            bscore = boosts.get(atom["id"], 0.0)
            if high_hits > 0 or low_hits > 0 or bscore > 0:
                recons = _conflicts_for_id(None, atom["id"], fallback)
                atom_copy = {**atom, "conflict_ids": [c["id"] for c in recons]}
                candidates[atom["id"]] = {
                    "atom": atom_copy,
                    "fts_score": min(10.0, (high_hits * 1.2 + low_hits * 0.3)),
                    "route_boost": bscore,
                }

    # Build weighted base-query stem targets so rare domain terms outweigh conversational words
    q_stem_weights: Dict[str, float] = {}
    for t in base_tokens:
        st = stem_token(t)
        base_idf = idf_map.get(st, default_idf)
        is_weak = (t in WEAK_QUERY_TOKENS) or (st in WEAK_STEMS)
        w = base_idf * (0.25 if is_weak else 1.0)
        q_stem_weights[st] = max(q_stem_weights.get(st, 0.0), w)
    total_q_weight = sum(q_stem_weights.values()) or 1.0
    strong_q_stems = _strong_stems(query)

    # Apply explicit filters and track if filters hid relevant matches
    unfiltered_count = len(candidates)
    filtered: List[Dict[str, Any]] = []
    for aid, entry in candidates.items():
        atom = entry["atom"]
        if kind and atom.get("kind") != kind:
            continue
        if home and atom.get("home") != home:
            continue
        if source_id and atom.get("source_id") != source_id:
            continue
        if channel:
            ch_q = channel.strip().lower()
            if atom.get("channel_id", "").lower() != ch_q and atom.get("channel_label", "").lower() != ch_q:
                continue
        app = atom.get("applicability") or {}
        if stage and app.get("stage") and stage not in app.get("stage", []):
            continue
        if motion and app.get("motion") and motion not in app.get("motion", []):
            continue
        if funding and app.get("funding") and funding not in app.get("funding", []):
            continue

        # Weight hits in title/concepts/question_phrases higher than incidental boundary mentions
        title_stems = {
            stem_token(ct)
            for ct in normalize_tokens(" ".join([
                atom.get("title", ""),
                " ".join(atom.get("question_phrases", [])),
                " ".join(atom.get("concepts", [])),
                " ".join(atom.get("aliases", [])),
            ]))
        }
        stmt_stems = {stem_token(ct) for ct in normalize_tokens(atom.get("statement", ""))}
        detail_stems = {
            stem_token(ct)
            for ct in normalize_tokens(atom.get("mechanism", "") + " " + atom.get("boundary", ""))
        }

        matched_weight = 0.0
        matched_strong = 0
        for st, w in q_stem_weights.items():
            in_title = (st in title_stems) or (len(st) >= 5 and any(cs.startswith(st[:5]) for cs in title_stems))
            in_stmt = (st in stmt_stems) or (len(st) >= 5 and any(cs.startswith(st[:5]) for cs in stmt_stems))
            in_detail = (st in detail_stems) or (len(st) >= 5 and any(cs.startswith(st[:5]) for cs in detail_stems))
            field_mult = 1.0 if in_title else (0.75 if in_stmt else (0.35 if in_detail else 0.0))
            if field_mult > 0:
                matched_weight += w * field_mult
                if st in strong_q_stems:
                    matched_strong += 1

        cov_ratio = matched_weight / total_q_weight
        coverage_bonus = 18.0 * cov_ratio

        # Modulate anchor/route boosts by query relevance so off-topic sibling anchors don't dominate
        eff_boost = entry["route_boost"] * (0.4 + 0.6 * min(1.0, cov_ratio * 3.0))

        # Home alignment bonus only when atom has genuine query or route relevance
        h_bonus = 0.0
        if atom.get("home") in home_boosts and (matched_strong > 0 or entry["route_boost"] > 0):
            h_bonus = home_boosts[atom["home"]]

        total_score = entry["fts_score"] + eff_boost + h_bonus + coverage_bonus
        if app and any([stage, motion, funding]):
            if stage and stage in app.get("stage", []):
                total_score += 0.5
            if motion and motion in app.get("motion", []):
                total_score += 0.5
            if funding and funding in app.get("funding", []):
                total_score += 0.5
        entry["coverage_bonus"] = round(coverage_bonus, 4)
        entry["route_boost"] = round(eff_boost, 4)
        entry["matched_strong"] = matched_strong
        entry["total_score"] = round(total_score, 4)
        filtered.append(entry)

    if unfiltered_count > 0 and len(filtered) == 0:
        warnings.append(
            f"Strict filters hid {unfiltered_count} candidate atom(s); re-run without --kind/--home/--stage/--motion/--funding/--channel to inspect."
        )

    # Deterministic sort: highest score desc, then ID asc
    filtered.sort(key=lambda e: (-e["total_score"], e["atom"]["id"]))

    # Mechanism / source diversity pass: avoid 5 near-identical cards from 1 talk crowding out distinct insights
    per_source: Dict[str, int] = {}
    diverse_ordered: List[Dict[str, Any]] = []
    deferred: List[Dict[str, Any]] = []
    for entry in filtered:
        sid = entry["atom"]["source_id"]
        if per_source.get(sid, 0) < 2:
            per_source[sid] = per_source.get(sid, 0) + 1
            diverse_ordered.append(entry)
        else:
            deferred.append(entry)
    ordered = diverse_ordered + deferred

    # Warn on weak lexical overlap (including long out-of-domain or uncovered-subtopic queries
    # that accidentally match a few generic tokens or rare outliers with zero concept/route anchor).
    min_strong_needed = max(2, (len(strong_q_stems) * 45 + 99) // 100) if len(strong_q_stems) >= 5 else 2
    max_matched_strong = max((e.get("matched_strong", 0) for e in ordered[:3]), default=0)
    strong_cov = (max_matched_strong / len(strong_q_stems)) if strong_q_stems else 1.0
    if strong_q_stems and not boosts and (
        not ordered
        or (len(strong_q_stems) >= 4 and max_matched_strong <= 1)
        or (len(strong_q_stems) >= 6 and max_matched_strong <= 2 and strong_cov < 0.35)
        or (max_matched_strong < min_strong_needed and ordered[0]["total_score"] < 11.5)
    ):
        warnings.append(
            "Low-confidence lexical match: no domain routes, concepts, or strong multi-term anchors matched; check library scope before citing."
        )

    paged = ordered[offset : offset + limit]
    next_cursor = offset + limit if (offset + limit) < len(ordered) else None

    out_results: List[Dict[str, Any]] = []
    for entry in paged:
        atom = entry["atom"]
        exp = None
        if explain:
            matched_tokens = sorted(set(base_tokens) & set(normalize_tokens(
                f"{atom.get('title', '')} {atom.get('statement', '')} {' '.join(atom.get('concepts', []))}"
            )))
            exp = {
                "score": entry["total_score"],
                "fts_score": round(entry["fts_score"], 4),
                "coverage_bonus": entry.get("coverage_bonus", 0.0),
                "route_or_concept_boost": round(entry["route_boost"], 4),
                "matched_tokens": matched_tokens,
                "matched_routes_or_concepts": route_notes,
            }
        out_results.append(_format_atom_compact(atom, slug, explain=exp))

    return {
        "slug": slug,
        "build_revision": manifest.get("build_revision"),
        "operation": "search",
        "retrieval_mode": mode,
        "applied_filters": {
            "query": query,
            "kind": kind,
            "home": home,
            "stage": stage,
            "motion": motion,
            "funding": funding,
            "source_id": source_id,
            **({"channel": channel} if channel else {}),
            "limit": limit,
            "offset": offset,
        },
        "total_candidates": len(ordered),
        "results": out_results,
        "matched_routes": matched_routes,
        "warnings": warnings,
        "next_cursor": next_cursor,
    }


def cmd_search(manifest: Dict[str, Any], conn: Optional[sqlite3.Connection], mode: str, warnings: List[str], args: argparse.Namespace) -> Dict[str, Any]:
    return _run_search_core(
        manifest=manifest,
        conn=conn,
        mode=mode,
        warnings=warnings,
        query=args.query,
        kind=args.kind,
        home=args.home,
        stage=args.stage,
        motion=args.motion,
        funding=args.funding,
        source_id=args.source,
        channel=args.channel,
        fts_raw=args.fts_raw,
        limit=args.limit,
        offset=args.offset,
        explain=args.explain,
    )


def cmd_home(manifest: Dict[str, Any], conn: Optional[sqlite3.Connection], mode: str, warnings: List[str], args: argparse.Namespace) -> Dict[str, Any]:
    """List a bounded page of distinct active atom IDs and short titles in one taxonomy home."""
    slug = manifest["slug"]
    if conn is not None:
        total = conn.execute(
            "SELECT count(*) AS c FROM atoms WHERE home = ? AND status = 'active'", (args.home_path,)
        ).fetchone()["c"]
        rows = conn.execute(
            "SELECT * FROM atoms WHERE home = ? AND status = 'active' ORDER BY kind, id LIMIT ? OFFSET ?",
            (args.home_path, args.limit, args.offset),
        ).fetchall()
        results = [_format_atom_compact(_row_to_atom(conn, r), slug) for r in rows]
    else:
        fb = _load_fallback_data()
        matching = sorted(
            [a for a in fb["atoms"] if a.get("home") == args.home_path and a.get("status") == "active"],
            key=lambda x: (x.get("kind", ""), x["id"]),
        )
        total = len(matching)
        results = [_format_atom_compact(a, slug) for a in matching[args.offset : args.offset + args.limit]]

    if total == 0:
        warnings.append(f"No active atoms found under home '{args.home_path}'.")
    next_cursor = args.offset + args.limit if (args.offset + args.limit) < total else None
    return {
        "slug": slug,
        "build_revision": manifest.get("build_revision"),
        "operation": "home",
        "retrieval_mode": mode,
        "applied_filters": {"home": args.home_path, "limit": args.limit, "offset": args.offset},
        "total_in_home": total,
        "results": results,
        "warnings": warnings,
        "next_cursor": next_cursor,
    }


def cmd_related(manifest: Dict[str, Any], conn: Optional[sqlite3.Connection], mode: str, warnings: List[str], args: argparse.Namespace) -> Dict[str, Any]:
    """Inspect bidirectional links (forward + incoming) and reconciliation conflicts for an atom."""
    slug = manifest["slug"]
    local_id, err = parse_qualified_id(args.id, slug)
    if err:
        return {
            "slug": slug,
            "build_revision": manifest.get("build_revision"),
            "operation": "related",
            "retrieval_mode": mode,
            "applied_filters": {"id": args.id},
            "results": [],
            "warnings": warnings + [err],
            "next_cursor": None,
        }
    fb = _load_fallback_data() if conn is None else None
    rels = _relations_for_id(conn, local_id, fb)
    recons = _conflicts_for_id(conn, local_id, fb)

    neighbor_ids = sorted({r["to_id"] for r in rels["outgoing"]} | {r["from_id"] for r in rels["incoming"]})
    neighbors: List[Dict[str, Any]] = []
    for nid in neighbor_ids:
        if conn is not None:
            row = conn.execute("SELECT * FROM atoms WHERE id = ?", (nid,)).fetchone()
            if row is not None:
                neighbors.append(_format_atom_compact(_row_to_atom(conn, row), slug))
        else:
            assert fb is not None
            if nid in fb["by_id"]:
                neighbors.append(_format_atom_compact(fb["by_id"][nid], slug))

    return {
        "slug": slug,
        "build_revision": manifest.get("build_revision"),
        "operation": "related",
        "retrieval_mode": mode,
        "applied_filters": {"id": local_id},
        "outgoing_links": rels["outgoing"],
        "incoming_links": rels["incoming"],
        "reconciliations": recons,
        "results": neighbors,
        "warnings": warnings,
        "next_cursor": None,
    }


def cmd_evidence(manifest: Dict[str, Any], conn: Optional[sqlite3.Connection], mode: str, warnings: List[str], args: argparse.Namespace) -> Dict[str, Any]:
    """Return verbatim passage, surrounding timed cues, speaker role, caption type, and timestamp URL."""
    slug = manifest["slug"]
    local_id, err = parse_qualified_id(args.id, slug)
    if err:
        return {"slug": slug, "operation": "evidence", "retrieval_mode": mode, "results": [], "warnings": warnings + [err]}

    fb = _load_fallback_data() if conn is None else None
    atom: Optional[Dict[str, Any]] = None
    if conn is not None:
        row = conn.execute("SELECT * FROM atoms WHERE id = ?", (local_id,)).fetchone()
        if row is not None:
            atom = _row_to_atom(conn, row)
    else:
        assert fb is not None
        atom = fb["by_id"].get(local_id)

    if atom is None:
        return {
            "slug": slug,
            "build_revision": manifest.get("build_revision"),
            "operation": "evidence",
            "retrieval_mode": mode,
            "applied_filters": {"id": local_id},
            "results": [],
            "warnings": warnings + [f"Atom '{local_id}' not found."],
            "next_cursor": None,
        }

    cues_path = LIB_ROOT / "corpus" / "transcripts" / f"{atom['source_id']}.cues.json"
    cues_data = json.loads(cues_path.read_text(encoding="utf-8")) if cues_path.exists() else {"cues": []}
    cues_list = cues_data.get("cues", [])

    enriched_spans = []
    for sp in atom.get("evidence_spans", []):
        cs = max(0, int(sp.get("cue_start", 0)) - args.context_cues)
        ce = min(len(cues_list) - 1, int(sp.get("cue_end", 0)) + args.context_cues) if cues_list else -1
        nearby = cues_list[cs : ce + 1] if ce >= cs and cues_list else []
        enriched_spans.append({**sp, "nearby_cues": nearby})

    return {
        "slug": slug,
        "build_revision": manifest.get("build_revision"),
        "operation": "evidence",
        "retrieval_mode": mode,
        "applied_filters": {"id": local_id, "context_cues": args.context_cues},
        "results": [
            {
                "qualified_id": f"{slug}:{atom['id']}",
                "source_id": atom["source_id"],
                "source_title": atom.get("source_title"),
                "source_date": atom.get("source_date"),
                **({"channel_id": atom["channel_id"]} if atom.get("channel_id") else {}),
                **({"channel_label": atom["channel_label"]} if atom.get("channel_label") else {}),
                "speaker": atom.get("speaker"),
                "speaker_role": atom.get("speaker_role"),
                "caption_type": atom.get("caption_type"),
                "evidence_type": atom.get("evidence_type"),
                "evidence_group": atom.get("evidence_group"),
                "numbers": atom.get("numbers", []),
                "visual_dependency": atom.get("visual_dependency", "none"),
                "visual_anchors": atom.get("visual_anchors", []),
                "media_constraints": atom.get("media_constraints", []),
                "spans": enriched_spans,
            }
        ],
        "warnings": warnings,
        "next_cursor": None,
    }


def cmd_brief(manifest: Dict[str, Any], conn: Optional[sqlite3.Connection], mode: str, warnings: List[str], args: argparse.Namespace) -> Dict[str, Any]:
    """
    Assemble a decision reading brief:
    primary candidates + 1-hop implementing/measuring/qualifying neighbors + direct conflicts + required facts.
    """
    slug = manifest["slug"]
    search_res = _run_search_core(
        manifest=manifest,
        conn=conn,
        mode=mode,
        warnings=list(warnings),
        query=args.decision,
        stage=args.stage,
        motion=args.motion,
        funding=args.funding,
        channel=args.channel,
        limit=args.limit,
        offset=0,
        explain=args.explain,
    )
    primary = search_res["results"]
    primary_ids = {r["id"] for r in primary}
    fb = _load_fallback_data() if conn is None else None

    supporting_neighbors: List[Dict[str, Any]] = []
    conflicts: Dict[str, Dict[str, Any]] = {}
    seen_neighbor_ids: Set[str] = set()
    rel_priority = {
        "qualifies": 0,
        "contrasts": 1,
        "measures": 2,
        "requires": 3,
        "implements": 4,
        "supports": 5,
        "example_of": 6,
        "supersedes": 7,
    }

    # Gather prioritized 1-hop edges per primary atom, then interleave round-robin
    # so every top-5 result can surface its own qualifying/limiting boundary.
    per_primary_edges: List[List[Dict[str, Any]]] = []
    for r in primary:
        aid = r["id"]
        for c in _conflicts_for_id(conn, aid, fb):
            conflicts[c["id"]] = c
        rels = _relations_for_id(conn, aid, fb)
        edges = rels["outgoing"] + rels["incoming"]
        edges.sort(key=lambda e: (rel_priority.get(e["relation"], 9), e["to_id"], e["from_id"]))
        per_primary_edges.append(edges)

    max_rounds = max((len(e) for e in per_primary_edges), default=0)
    for round_idx in range(max_rounds):
        if len(supporting_neighbors) >= 12:
            break
        for edges in per_primary_edges:
            if len(supporting_neighbors) >= 12:
                break
            if round_idx >= len(edges):
                continue
            edge = edges[round_idx]
            nid = edge["to_id"] if edge["direction"] == "outgoing" else edge["from_id"]
            if nid in primary_ids or nid in seen_neighbor_ids:
                continue
            seen_neighbor_ids.add(nid)
            if conn is not None:
                row = conn.execute("SELECT * FROM atoms WHERE id = ? AND status = 'active'", (nid,)).fetchone()
                if row is not None:
                    comp = _format_atom_compact(_row_to_atom(conn, row), slug)
                    comp["link_context"] = f"{edge['relation']} ({edge['direction']}): {edge['reason']}"
                    supporting_neighbors.append(comp)
            else:
                assert fb is not None
                if nid in fb["by_id"] and fb["by_id"][nid].get("status") == "active":
                    comp = _format_atom_compact(fb["by_id"][nid], slug)
                    comp["link_context"] = f"{edge['relation']} ({edge['direction']}): {edge['reason']}"
                    supporting_neighbors.append(comp)

    required_facts: List[str] = []
    seen_rf: Set[str] = set()
    for rt in search_res["matched_routes"]:
        for rf in rt.get("required_facts", []):
            if rf not in seen_rf:
                seen_rf.add(rf)
                required_facts.append(rf)
    for r in primary:
        if r.get("operator_test") and r["operator_test"] not in seen_rf:
            seen_rf.add(r["operator_test"])
            required_facts.append(f"[{r['qualified_id']}] {r['operator_test']}")

    return {
        "slug": slug,
        "build_revision": manifest.get("build_revision"),
        "operation": "brief",
        "retrieval_mode": mode,
        "applied_filters": search_res["applied_filters"],
        "results": primary,
        "supporting_and_limiting_neighbors": supporting_neighbors,
        "conflicts": list(conflicts.values()),
        "matched_routes": search_res["matched_routes"],
        "required_facts_and_tests": required_facts,
        "warnings": search_res["warnings"],
        "next_cursor": search_res["next_cursor"],
    }


def format_human(payload: Dict[str, Any]) -> str:
    """Render concise readable text output for terminal & agent inspection."""
    lines = [
        f"=== {payload['slug']} ({payload.get('operation')}, mode={payload.get('retrieval_mode')}, rev={payload.get('build_revision')}) ==="
    ]
    for w in payload.get("warnings", []):
        lines.append(f"WARNING: {w}")
    op = payload.get("operation")
    if op == "evidence":
        for item in payload.get("results", []):
            ch_tag = f" | channel={item['channel_label']}" if item.get("channel_label") else ""
            lines.append(f"\n{item['qualified_id']} | {item['source_title']} ({item['source_date']}){ch_tag} | speaker={item['speaker']} ({item['speaker_role']}) | caption={item['caption_type']} | type={item['evidence_type']}")
            for sp in item.get("spans", []):
                lines.append(f"  [{sp['role']}] {sp['start_sec']}s-{sp['end_sec']}s -> {sp['timestamp_url']}")
                lines.append(f"  Quote: {sp['quote']}")
        return "\n".join(lines)

    for r in payload.get("results", []):
        if r.get("status") in ("retired", "superseded"):
            lines.append(f"\n- {r['qualified_id']} [{r['status'].upper()}] replaced_by={r.get('replaced_by')} reason={r.get('reason')}")
            continue
        loc = r.get("evidence_locator", {})
        ch_suffix = f", channel={loc['channel_label']}" if loc.get("channel_label") else ""
        lines.append(f"\n- {r['qualified_id']} [{r['kind']}] ({r['home']}) :: {r['title']}")
        lines.append(f"  Statement: {r['statement']}")
        lines.append(f"  Boundary:  {r['boundary']}")
        lines.append(f"  Test:      {r['operator_test']}")
        lines.append(f"  Evidence:  {loc.get('timestamp_url')} ({r.get('evidence_type')}, speaker={r.get('speaker_role')}{ch_suffix})")
        if r.get("visual_anchors"):
            lines.append(f"  Visuals ({r.get('visual_dependency', 'helpful')}):")
            for va in r["visual_anchors"]:
                lines.append(f"    [{va.get('role')}] {va.get('asset_path')} @ {va.get('timestamp_sec')}s — {va.get('observed_on_screen')}")
        if r.get("conflict_ids"):
            lines.append(f"  CONFLICTS: {', '.join(r['conflict_ids'])} (inspect reconciliation before applying!)")
        if r.get("explain"):
            lines.append(f"  Explain:   {r['explain']}")

    if payload.get("supporting_and_limiting_neighbors"):
        lines.append("\nSupporting / Limiting 1-Hop Neighbors:")
        for n in payload["supporting_and_limiting_neighbors"]:
            lines.append(f"  * {n['qualified_id']} [{n['kind']}] ({n['link_context']}) :: {n['statement']}")

    if payload.get("conflicts"):
        lines.append("\nUnresolved / Split Conflicts:")
        for c in payload["conflicts"]:
            parts = c.get("participants") or []
            ch_labels = list(dict.fromkeys(p.get("channel_label", "") for p in parts if p.get("channel_label")))
            vs_tag = f" [{' vs '.join(ch_labels)}]" if ch_labels else ""
            lines.append(f"  ! {c['id']} ({c['resolution_status']}){vs_tag}: {c['apparent_tension']} | Split: {c['separating_condition']}")

    if payload.get("required_facts_and_tests"):
        lines.append("\nRequired Facts & Operator Checks:")
        for rf in payload["required_facts_and_tests"]:
            lines.append(f"  ? {rf}")

    if op == "related":
        lines.append("\nOutgoing Links:")
        for l in payload.get("outgoing_links", []):
            lines.append(f"  -> {l['relation']} {l['to_id']}: {l['reason']}")
        lines.append("Incoming Links:")
        for l in payload.get("incoming_links", []):
            lines.append(f"  <- {l['from_id']} {l['relation']}: {l['reason']}")

    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Read-only query tool for compiled reference libraries")
    sub = parser.add_subparsers(dest="command", required=True)

    p_get = sub.add_parser("get", help="Lookup exact atom ID(s)")
    p_get.add_argument("ids", nargs="+")
    p_get.add_argument("--full", action="store_true")
    p_get.add_argument("--json", action="store_true")

    p_search = sub.add_parser("search", help="Plain-language search across all homes")
    p_search.add_argument("query")
    p_search.add_argument("--kind", default=None)
    p_search.add_argument("--home", default=None)
    p_search.add_argument("--stage", default=None)
    p_search.add_argument("--motion", default=None)
    p_search.add_argument("--funding", default=None)
    p_search.add_argument("--source", default=None)
    p_search.add_argument("--channel", default=None, help="Filter by channel_id or channel_label (case-insensitive)")
    p_search.add_argument("--fts-raw", action="store_true")
    p_search.add_argument("--limit", type=int, default=5)
    p_search.add_argument("--offset", type=int, default=0)
    p_search.add_argument("--explain", action="store_true")
    p_search.add_argument("--json", action="store_true")

    p_home = sub.add_parser("home", help="Browse a single taxonomy home")
    p_home.add_argument("home_path")
    p_home.add_argument("--limit", type=int, default=20)
    p_home.add_argument("--offset", type=int, default=0)
    p_home.add_argument("--json", action="store_true")

    p_rel = sub.add_parser("related", help="Inspect bidirectional links and conflicts")
    p_rel.add_argument("id")
    p_rel.add_argument("--json", action="store_true")

    p_ev = sub.add_parser("evidence", help="Inspect timed transcript evidence")
    p_ev.add_argument("id")
    p_ev.add_argument("--context-cues", type=int, default=2)
    p_ev.add_argument("--json", action="store_true")

    p_brief = sub.add_parser("brief", help="Assemble a decision reading list")
    p_brief.add_argument("decision")
    p_brief.add_argument("--stage", default=None)
    p_brief.add_argument("--motion", default=None)
    p_brief.add_argument("--funding", default=None)
    p_brief.add_argument("--channel", default=None, help="Filter primary results by channel_id or channel_label")
    p_brief.add_argument("--limit", type=int, default=5)
    p_brief.add_argument("--explain", action="store_true")
    p_brief.add_argument("--json", action="store_true")

    # Separate known flags from positional atom IDs so YouTube IDs starting
    # with '-' (e.g. -EV-P4CQYCE-001) are never parsed as CLI options.
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] in {"get", "related", "evidence"} and "--" not in raw_argv:
        cmd = raw_argv[0]
        flags: List[str] = []
        pos: List[str] = []
        idx = 1
        while idx < len(raw_argv):
            tok = raw_argv[idx]
            if tok == "--context-cues" and cmd == "evidence" and idx + 1 < len(raw_argv):
                flags.extend([tok, raw_argv[idx + 1]])
                idx += 2
            elif tok in {"--json", "--full", "-h", "--help"} or tok.startswith("--context-cues="):
                flags.append(tok)
                idx += 1
            else:
                pos.append(tok)
                idx += 1
        if any(p.startswith("-") for p in pos) and not any(f in {"-h", "--help"} for f in flags):
            raw_argv = [cmd, *flags, "--", *pos]
    args = parser.parse_args(raw_argv)
    manifest = load_manifest()
    conn, mode, warnings = open_readonly_db(manifest)
    try:
        dispatch = {
            "get": cmd_get,
            "search": cmd_search,
            "home": cmd_home,
            "related": cmd_related,
            "evidence": cmd_evidence,
            "brief": cmd_brief,
        }
        payload = dispatch[args.command](manifest, conn, mode, warnings, args)
    finally:
        if conn is not None:
            conn.close()

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_human(payload))


if __name__ == "__main__":
    main()
