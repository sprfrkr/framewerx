"""
Stage 4: Resumable batch planner & cue-bounded transcript chunker.

Compares corpus/catalog.json against existing insights/extracts/*.json, schedules
only pending or hash/prompt-invalidated sources, supports targeted calibration runs,
and emits cue-bounded chunk assignments for long transcripts so middle/closing content
cannot be lost.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import get_build_paths, log, read_json, write_json_atomic


def plan_cue_chunks(cues_doc: Dict[str, Any], max_words_per_chunk: int = 8500, overlap_cues: int = 8) -> List[Dict[str, Any]]:
    """Split a long transcript at cue boundaries with overlap so full coverage is tracked."""
    cues = cues_doc.get("cues", [])
    if not cues:
        return []
    chunks: List[Dict[str, Any]] = []
    start_idx = 0
    n = len(cues)
    while start_idx < n:
        words = 0
        end_idx = start_idx
        while end_idx < n:
            words += len(cues[end_idx]["text"].split())
            if words >= max_words_per_chunk and end_idx > start_idx:
                break
            end_idx += 1
        if end_idx >= n:
            end_idx = n - 1
        chunks.append({
            "chunk_index": len(chunks),
            "cue_start": cues[start_idx]["cue_index"],
            "cue_end": cues[end_idx]["cue_index"],
            "start_sec": cues[start_idx]["start_sec"],
            "end_sec": cues[end_idx]["end_sec"],
            "clean_char_start": cues[start_idx]["clean_char_start"],
            "clean_char_end": cues[end_idx]["clean_char_end"],
            "word_count": words,
        })
        if end_idx == n - 1:
            break
        next_start = max(start_idx + 1, end_idx - overlap_cues + 1)
        start_idx = next_start
    return chunks


def prepare_batches(
    slug: str,
    workers: int = 6,
    calibrate_ids: Optional[List[str]] = None,
    max_words_per_chunk: int = 8500,
) -> Dict[str, Any]:
    """Create balanced extraction batch manifests and track awaiting_review state."""
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    catalog = read_json(ws / "corpus" / "catalog.json")
    prompt_ver = cfg["prompt_versions"]["extract"]
    extracts_dir = ws / "insights" / "extracts"
    batches_dir = paths["batches"]
    batches_dir.mkdir(parents=True, exist_ok=True)

    # Clear old batch files so the new plan reflects exact current pending work
    for old_b in batches_dir.glob("batch_*.json"):
        old_b.unlink()

    usable = [s for s in catalog["sources"] if s.get("fetch_status") in ("fetched", "partial")]
    if calibrate_ids:
        cal_set = set(calibrate_ids)
        usable = [s for s in usable if s["id"] in cal_set]

    pending: List[Dict[str, Any]] = []
    already_ready: List[str] = []
    for src in usable:
        sid = src["id"]
        ext_path = extracts_dir / f"{sid}.json"
        needs = True
        reason = "missing_extract"
        if ext_path.exists():
            ext = read_json(ext_path)
            if (
                ext.get("clean_sha256") == src.get("clean_sha256")
                and ext.get("prompt_version") == prompt_ver
                and ext.get("second_pass") is True
                and ext.get("review_status") == "reviewed"
            ):
                needs = False
            elif ext.get("clean_sha256") != src.get("clean_sha256"):
                reason = "transcript_hash_changed"
            elif ext.get("prompt_version") != prompt_ver:
                reason = "prompt_version_changed"
            else:
                reason = f"incomplete_review ({ext.get('review_status')})"
        if needs:
            cues_doc = read_json(ws / src["cues_path"])
            chunks = plan_cue_chunks(cues_doc, max_words_per_chunk=max_words_per_chunk)
            pending.append({
                "source_id": sid,
                "title": src["title"],
                "series": src.get("series"),
                "word_count": src.get("word_count", 0),
                "cue_count": src.get("cue_count", 0),
                "clean_sha256": src.get("clean_sha256"),
                "prompt_version": prompt_ver,
                "reason": reason,
                "transcript_path": str(ws / src["local_path"]),
                "cues_path": str(ws / src["cues_path"]),
                "extract_output_path": str(ext_path),
                "chunks": chunks,
            })
        else:
            already_ready.append(sid)

    # Greedy LPT load balancing across worker batches by word_count
    pending_sorted = sorted(pending, key=lambda x: -(x["word_count"] or 0))
    n_batches = max(1, min(workers, len(pending_sorted))) if pending_sorted else 0
    buckets: List[List[Dict[str, Any]]] = [[] for _ in range(n_batches)]
    bucket_words = [0] * n_batches
    for item in pending_sorted:
        min_i = min(range(n_batches), key=lambda i: bucket_words[i])
        buckets[min_i].append(item)
        bucket_words[min_i] += item["word_count"] or 0

    batch_files: List[str] = []
    for i, items in enumerate(buckets, start=1):
        bpath = batches_dir / f"batch_{i:02d}.json"
        write_json_atomic(
            bpath,
            {
                "batch_index": i,
                "slug": slug,
                "total_words": sum(x["word_count"] or 0 for x in items),
                "sources": items,
            },
        )
        batch_files.append(str(bpath))

    ten_longest = [
        {"id": s["id"], "title": s["title"], "word_count": s.get("word_count", 0)}
        for s in sorted(usable, key=lambda x: -(x.get("word_count") or 0))[:10]
    ]

    status = "awaiting_review" if pending else "ready_for_compile"
    plan = {
        "slug": slug,
        "status": status,
        "mode": "calibration" if calibrate_ids else "full",
        "ready_count": len(already_ready),
        "pending_count": len(pending),
        "batch_files": batch_files,
        "ten_longest_sources": ten_longest,
        "next_validation_cmd": f"python3 -m builder validate --slug {slug} --scope source",
    }
    write_json_atomic(paths["reports"] / "batch_plan.json", plan)
    log(
        "prepare",
        f"Status={status} ready={len(already_ready)} pending={len(pending)} batches={len(batch_files)}",
    )
    if pending:
        log("prepare", f"Awaiting agent two-pass extraction + review. Run: {plan['next_validation_cmd']}")
    return plan


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Prepare resumable extraction batches")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--calibrate-ids", default="")
    parser.add_argument("--max-words-per-chunk", type=int, default=8500)
    args = parser.parse_args(argv)
    cal = [s.strip() for s in args.calibrate_ids.split(",") if s.strip()] or None
    prepare_batches(
        args.slug,
        workers=args.workers,
        calibrate_ids=cal,
        max_words_per_chunk=args.max_words_per_chunk,
    )


if __name__ == "__main__":
    main()
