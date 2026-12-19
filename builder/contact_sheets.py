"""
Build compact 3x3 keyframe contact sheets for multimodal extraction workers.

Reads `corpus/visuals/<sid>/visual_index.json`, groups extracted keyframes into
3x3 JPEG montages under `.build/<slug>/tmp_sheets/<sid>/`, and writes a matching
`sheets_index.json` mapping each row/col cell to its exact keyframe filename,
timestamp, cue index, and selection reason.

Using contact sheets lets vision-capable extraction workers scan ~36-40 keyframes
in 4-5 image reads instead of 40 separate reads, drastically cutting multimodal
token pressure and avoiding [resource_exhausted] errors. Workers still open the
original full-resolution 854x480 keyframe whenever a cell contains fine text
(formulas, hex codes, tables, or UI sliders).

Note: Local ffmpeg lacks libfreetype (`drawtext`) and Pillow is not installed,
so sheets are built with ffmpeg `xstack` (or single-image copy) plus a deterministic
JSON coordinate sidecar (`R1C1`..`R3C3`). These sheets live strictly under
`.build/<slug>/tmp_sheets/` and are never published into the final library directory.
"""

from __future__ import annotations

import argparse
import math
import subprocess
from pathlib import Path
from typing import Any, Dict, List

from .common import get_build_paths, log, read_json, write_json_atomic


def _build_single_sheet(
    frame_paths: List[Path],
    out_path: Path,
    cols: int,
    rows: int,
    tile_w: int,
    tile_h: int,
    jpeg_q: int,
    timeout_sec: int = 30,
) -> None:
    """Assemble up to cols*rows JPEG frames into one fixed-grid contact sheet using ffmpeg."""
    # Build input args and per-cell scale/pad filters; pad missing tail cells with dark slate.
    cmd: List[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for fp in frame_paths:
        cmd.extend(["-i", str(fp)])

    total_cells = cols * rows
    filter_parts: List[str] = []
    layout_parts: List[str] = []

    for idx in range(len(frame_paths)):
        filter_parts.append(
            f"[{idx}:v]scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease,"
            f"pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2:color=0x111111,setsar=1[v{idx}]"
        )
    # Fill any remaining grid slots with solid dark tiles so xstack geometry stays exact.
    for idx in range(len(frame_paths), total_cells):
        filter_parts.append(f"color=c=0x111111:s={tile_w}x{tile_h}:d=1[v{idx}]")

    inputs_str = "".join(f"[v{i}]" for i in range(total_cells))
    for idx in range(total_cells):
        r = idx // cols
        c = idx % cols
        layout_parts.append(f"{c * tile_w}_{r * tile_h}")

    filter_parts.append(
        f"{inputs_str}xstack=inputs={total_cells}:layout={'|'.join(layout_parts)}[out]"
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[out]",
            "-frames:v",
            "1",
            "-q:v",
            str(jpeg_q),
            str(out_path),
        ]
    )

    subprocess.run(cmd, check=True, timeout=timeout_sec)


def generate_sheets_for_source(
    ws: Path,
    sheets_root: Path,
    sid: str,
    cols: int = 3,
    rows: int = 3,
    tile_w: int = 480,
    tile_h: int = 270,
    jpeg_q: int = 5,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate 3x3 contact sheets + sheets_index.json for one video source."""
    vindex_path = ws / "corpus" / "visuals" / sid / "visual_index.json"
    if not vindex_path.exists():
        return {"source_id": sid, "status": "missing_visual_index", "sheets": 0}

    vindex = read_json(vindex_path)
    frames = vindex.get("keyframes") or vindex.get("frames") or []
    if not frames:
        return {"source_id": sid, "status": "no_frames", "sheets": 0}

    out_dir = sheets_root / sid
    out_index_path = out_dir / "sheets_index.json"
    if out_index_path.exists() and not force:
        existing = read_json(out_index_path)
        return {
            "source_id": sid,
            "status": "cached",
            "sheets": len(existing.get("sheets", [])),
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    per_sheet = cols * rows
    total_sheets = math.ceil(len(frames) / per_sheet)
    sheets_meta: List[Dict[str, Any]] = []

    for s_idx in range(total_sheets):
        chunk = frames[s_idx * per_sheet : (s_idx + 1) * per_sheet]
        frame_paths = [ws / item["asset_path"] for item in chunk]
        missing = [p for p in frame_paths if not p.exists()]
        if missing:
            raise FileNotFoundError(f"{sid}: missing keyframe {missing[0]}")

        sheet_name = f"sheet_{s_idx + 1:02d}.jpg"
        sheet_path = out_dir / sheet_name
        _build_single_sheet(
            frame_paths=frame_paths,
            out_path=sheet_path,
            cols=cols,
            rows=rows,
            tile_w=tile_w,
            tile_h=tile_h,
            jpeg_q=jpeg_q,
        )

        cells: List[Dict[str, Any]] = []
        for idx, item in enumerate(chunk):
            r = (idx // cols) + 1
            c = (idx % cols) + 1
            cells.append(
                {
                    "cell": f"R{r}C{c}",
                    "asset_path": item["asset_path"],
                    "filename": item.get("filename", Path(item["asset_path"]).name),
                    "timestamp_sec": item.get("timestamp_sec"),
                    "cue_index": item.get("cue_index"),
                    "trigger": item.get("trigger", ""),
                    "ocr_preview": (item.get("ocr_text_hint") or "")[:90].replace("\n", " "),
                }
            )

        sheets_meta.append(
            {
                "sheet_path": str(sheet_path),
                "sheet_name": sheet_name,
                "grid": f"{cols}x{rows}",
                "tile_size": f"{tile_w}x{tile_h}",
                "time_range_sec": [
                    chunk[0].get("timestamp_sec"),
                    chunk[-1].get("timestamp_sec"),
                ],
                "cells": cells,
            }
        )

    payload = {
        "source_id": sid,
        "frame_count": len(frames),
        "cols": cols,
        "rows": rows,
        "tile_w": tile_w,
        "tile_h": tile_h,
        "sheets": sheets_meta,
    }
    write_json_atomic(out_index_path, payload)
    return {"source_id": sid, "status": "built", "sheets": len(sheets_meta)}


def generate_all_sheets(
    slug: str,
    only_ids: Optional[List[str]] = None,
    cols: int = 3,
    rows: int = 3,
    tile_w: int = 480,
    tile_h: int = 270,
    quality: int = 5,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate contact sheets across selected (or all) visual sources for `slug`."""
    paths = get_build_paths(slug)
    ws = paths["workspace"]
    sheets_root = paths["base"] / "tmp_sheets"

    if only_ids:
        target_ids = list(only_ids)
    else:
        visuals_dir = ws / "corpus" / "visuals"
        if not visuals_dir.exists():
            log("sheets", f"No visuals directory found at {visuals_dir}; run 'visuals' first.")
            return {"built": 0, "cached": 0, "skipped": 0, "sheets_root": str(sheets_root)}
        target_ids = sorted(
            d.name for d in visuals_dir.iterdir() if d.is_dir() and (d / "visual_index.json").exists()
        )

    log("sheets", f"Generating {cols}x{rows} contact sheets for {len(target_ids)} sources...")
    built = cached = skipped = 0
    for idx, sid in enumerate(target_ids, 1):
        res = generate_sheets_for_source(
            ws=ws,
            sheets_root=sheets_root,
            sid=sid,
            cols=cols,
            rows=rows,
            tile_w=tile_w,
            tile_h=tile_h,
            jpeg_q=quality,
            force=force,
        )
        if res["status"] == "built":
            built += 1
            log("sheets", f"  [{idx}/{len(target_ids)}] {sid}: built {res['sheets']} sheets")
        elif res["status"] == "cached":
            cached += 1
        else:
            skipped += 1
            log("sheets", f"  [{idx}/{len(target_ids)}] {sid}: {res['status']}")
    log("sheets", f"Done: built={built} cached={cached} skipped={skipped} -> {sheets_root}")
    return {"built": built, "cached": cached, "skipped": skipped, "sheets_root": str(sheets_root)}


def main(argv: Optional[List[str]] = None) -> None:
    """CLI entrypoint to generate contact sheets for one, several, or all sources."""
    parser = argparse.ArgumentParser(description="Build 3x3 keyframe contact sheets")
    parser.add_argument("--slug", required=True, help="Framework build slug under .build/")
    parser.add_argument("--ids", default="", help="Comma-separated source IDs (default: all)")
    parser.add_argument("--cols", type=int, default=3)
    parser.add_argument("--rows", type=int, default=3)
    parser.add_argument("--tile-w", type=int, default=480)
    parser.add_argument("--tile-h", type=int, default=270)
    parser.add_argument("--quality", type=int, default=5)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    only_ids = [x.strip() for x in args.ids.split(",") if x.strip()] or None
    generate_all_sheets(
        slug=args.slug,
        only_ids=only_ids,
        cols=args.cols,
        rows=args.rows,
        tile_w=args.tile_w,
        tile_h=args.tile_h,
        quality=args.quality,
        force=args.force,
    )


if __name__ == "__main__":
    main()
