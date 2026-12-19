"""
Deterministic evidence-span anchor helper (`python3 -m builder anchor`).

Takes draft or reviewed per-source extract JSON files where agents supplied
exact verbatim `quote` strings from `corpus/transcripts/<id>.md` (and optional
`cue_hint` / `cue_start`), verifies exact verbatim substring match against
`clean_body`, and populates exact:
  - clean_char_start, clean_char_end
  - cue_start, cue_end
  - start_sec, end_sec
  - timestamp_url (?t=<int(start_sec)> or &t=<int(start_sec)>)

Also fills top-level extract metadata (`source_url`, `source_date`, `source_title`,
`word_count`, `clean_sha256`, `prompt_version`) from `corpus/catalog.json`.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import extract_clean_body, get_build_paths, log, read_json, sha256_file, write_json_atomic


def _format_ts_url(source_url: str, start_sec: float) -> str:
    """Append YouTube/video timestamp query param cleanly."""
    sec = max(0, int(start_sec))
    sep = "&" if "?" in source_url else "?"
    return f"{source_url}{sep}t={sec}"


def _all_occurrences(haystack: str, needle: str) -> List[int]:
    """Find every exact byte/char start index of `needle` in `haystack`."""
    out: List[int] = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx == -1:
            break
        out.append(idx)
        start = idx + 1
    return out


def _normalize_with_map(text: str) -> tuple[str, List[int]]:
    """Collapse whitespace runs into single spaces while mapping each normalized char index back to raw index."""
    chars: List[str] = []
    idx_map: List[int] = []
    in_ws = False
    for raw_i, ch in enumerate(text):
        if ch.isspace():
            if not in_ws and chars:
                chars.append(" ")
                idx_map.append(raw_i)
            in_ws = True
        else:
            chars.append(ch)
            idx_map.append(raw_i)
            in_ws = False
    if chars and chars[-1] == " ":
        chars.pop()
        idx_map.pop()
    return "".join(chars), idx_map


def _find_best_span(clean_body: str, cues: List[Dict[str, Any]], quote: str, cue_hint: Optional[int]) -> tuple[str, int, int]:
    """
    Locate `quote` inside `clean_body`. If paragraph wrapping turned `\\n\\n` into `' '`,
    recover the exact contiguous slice from `clean_body` and update `quote` so validation
    passes with 100% verbatim transcript characters.
    """
    matches = _all_occurrences(clean_body, quote)
    if matches:
        chosen = matches[0]
        if len(matches) > 1 and cue_hint is not None and 0 <= cue_hint < len(cues):
            hint_char = cues[cue_hint]["clean_char_start"]
            chosen = min(matches, key=lambda idx: abs(idx - hint_char))
        return quote, chosen, chosen + len(quote)

    # Whitespace-only recovery (e.g., paragraph break '\n\n' copied as single space)
    norm_quote = re.sub(r"\s+", " ", quote).strip()
    norm_body, idx_map = _normalize_with_map(clean_body)
    norm_matches = _all_occurrences(norm_body, norm_quote)
    if norm_matches:
        chosen_n = norm_matches[0]
        if len(norm_matches) > 1 and cue_hint is not None and 0 <= cue_hint < len(cues):
            hint_char = cues[cue_hint]["clean_char_start"]
            chosen_n = min(norm_matches, key=lambda nidx: abs(idx_map[nidx] - hint_char))
        raw_start = idx_map[chosen_n]
        raw_end = idx_map[chosen_n + len(norm_quote) - 1] + 1
        return clean_body[raw_start:raw_end], raw_start, raw_end

    raise ValueError(f"Quote not found in clean transcript: {quote[:90]!r}")


def anchor_single_extract(slug: str, source_id: str) -> Dict[str, Any]:
    """Anchor all quotes and evidence spans for `source_id` deterministically."""
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    catalog = read_json(ws / "corpus" / "catalog.json")
    meta_by_id = {s["id"]: s for s in catalog["sources"]}
    if source_id not in meta_by_id:
        raise SystemExit(f"[anchor] Unknown source_id: {source_id}")
    smeta = meta_by_id[source_id]

    ext_path = ws / "insights" / "extracts" / f"{source_id}.json"
    if not ext_path.exists():
        raise SystemExit(f"[anchor] Missing extract file: {ext_path}")
    ext = read_json(ext_path)

    clean_body, _ = extract_clean_body(ws / smeta["local_path"])
    cues_doc = read_json(ws / smeta["cues_path"])
    cues = cues_doc.get("cues", [])

    # Sync deterministic source metadata
    ext["schema_version"] = "1.0.0"
    ext["source_id"] = source_id
    ext["source_url"] = smeta["url"]
    ext["source_date"] = smeta["date"]
    ext["source_title"] = smeta["title"]
    ext["word_count"] = smeta.get("word_count") or len(clean_body.split())
    ext["clean_sha256"] = smeta["clean_sha256"]
    ext["prompt_version"] = cfg["prompt_versions"]["extract"]

    errors: List[str] = []
    for a_idx, atom in enumerate(ext.get("atoms", [])):
        aid = atom.get("id") or f"{source_id}-{a_idx + 1:03d}"
        atom["id"] = aid
        atom["source_id"] = source_id
        atom.setdefault("status", "active")
        atom.setdefault("revision", 1)
        atom.setdefault("caption_type", smeta.get("caption_type") or "auto")
        atom.setdefault("implements_insights", [])
        atom.setdefault("implemented_by_tactics", [])

        spans = atom.get("evidence_spans") or []
        if not spans and atom.get("quote"):
            spans = [{"quote": atom["quote"], "role": "primary"}]
        anchored_spans: List[Dict[str, Any]] = []
        for s_idx, sp in enumerate(spans):
            q_raw = sp.get("quote") or atom.get("quote", "")
            hint = sp.get("cue_hint") if isinstance(sp.get("cue_hint"), int) else (
                sp.get("cue_start") if isinstance(sp.get("cue_start"), int) else None
            )
            try:
                exact_q, c0, c1 = _find_best_span(clean_body, cues, q_raw, hint)
            except ValueError as exc:
                errors.append(f"{aid} span[{s_idx}]: {exc}")
                continue

            # Map [c0, c1) back to overlapping cues
            overlapping = [
                c for c in cues
                if not (c["clean_char_end"] <= c0 or c["clean_char_start"] >= c1)
            ]
            if not overlapping and cues:
                # Fallback to nearest cue if quote fell purely on whitespace boundary
                overlapping = [min(cues, key=lambda c: abs(c["clean_char_start"] - c0))]

            cs = overlapping[0]["cue_index"] if overlapping else 0
            ce = overlapping[-1]["cue_index"] if overlapping else 0
            ss = overlapping[0]["start_sec"] if overlapping else 0.0
            es = max(ss, overlapping[-1]["end_sec"]) if overlapping else 0.0

            anchored_spans.append({
                "quote": exact_q,
                "cue_start": cs,
                "cue_end": ce,
                "start_sec": ss,
                "end_sec": es,
                "clean_char_start": c0,
                "clean_char_end": c1,
                "timestamp_url": _format_ts_url(smeta["url"], ss),
                "role": sp.get("role", "primary"),
            })

        if anchored_spans:
            atom["evidence_spans"] = anchored_spans
            atom["quote"] = anchored_spans[0]["quote"]

        # Anchor optional visual_anchors deterministically (sha256, timestamp_url, nearest cue_index)
        v_anchors = atom.get("visual_anchors") or []
        for va_idx, va in enumerate(v_anchors):
            rel_path = str(va.get("asset_path", "")).strip()
            full_path = ws / rel_path
            if not rel_path or not full_path.exists():
                errors.append(f"{aid} visual_anchors[{va_idx}]: missing image asset {rel_path!r}")
                continue
            va["asset_sha256"] = sha256_file(full_path)
            ts = float(va.get("timestamp_sec", 0.0))
            va["timestamp_url"] = _format_ts_url(smeta["url"], ts)
            if va.get("cue_index") is None and cues:
                best_cue = min(cues, key=lambda c: abs((c["start_sec"] + c["end_sec"]) / 2.0 - ts))
                va["cue_index"] = int(best_cue["cue_index"])
            va.setdefault("frame_source", "storyboard" if "/storyboard/" in rel_path else ("comparison_strip" if "strip_" in rel_path else "keyframe"))

    if errors:
        raise SystemExit("[anchor] Failed anchoring quotes:\n  - " + "\n  - ".join(errors))

    write_json_atomic(ext_path, ext)
    log("anchor", f"Anchored {source_id}: {len(ext.get('atoms', []))} atoms verified against {len(cues)} cues.")
    return ext


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Anchor verbatim quotes to exact cue & char offsets")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--source-id", default=None, help="Anchor one extract; omit to anchor all existing extracts")
    args = parser.parse_args(argv)
    paths = get_build_paths(args.slug)
    ws = paths["workspace"]
    if args.source_id:
        anchor_single_extract(args.slug, args.source_id)
    else:
        for ext_p in sorted((ws / "insights" / "extracts").glob("*.json")):
            anchor_single_extract(args.slug, ext_p.stem)


if __name__ == "__main__":
    main()
