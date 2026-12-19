"""
Stage 3b: Visual evidence acquisition for visual/design frameworks (`python3 -m builder visuals`).

Two-tier acquisition controlled by `visual_policy` in `framework.json`:
  - Tier 1 (`storyboard_only` or `storyboard_plus_keyframes`): downloads YouTube `sb0`
    storyboard MHTML, extracts JPEG/WebP sprite sheets into `corpus/visuals/<id>/storyboard/`,
    measures sheet dimensions via `ffprobe`, writes `storyboard_index.json`, and deletes
    the temporary `.mhtml` file.
  - Tier 2 (`storyboard_plus_keyframes`): downloads a temporary video-only MP4 (<= max_temp_height)
    into `.build/<slug>/tmp_media/`, extracts crisp compressed JPEG keyframes at:
      1) chapter boundaries (+2s settle offset)
      2) transcript cues containing visual/deictic references (color, layout, before/after, "look", etc.)
      3) ffmpeg scene-change transitions (catching silent visual reveals)
    runs optional local `tesseract` OCR hints on each keyframe, writes `visual_index.json`,
    and immediately deletes the temporary MP4 in a `finally` block so published libraries
    stay lightweight and iCloud-friendly.

Also provides `build_pair_strip` to create side-by-side before/after comparison strips.
"""

from __future__ import annotations

import argparse
import email
import math
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import (
    get_build_paths,
    log,
    read_json,
    run_cmd,
    sha256_file,
    write_json_atomic,
)

# Domain-neutral deictic cues targeting spoken moments where on-screen context governs meaning.
# Frameworks can append domain-specific terms via `visual_policy.cue_terms` in `framework.json`.
DEFAULT_DEICTIC_CUES: Tuple[str, ...] = (
    r"look(?:s|ing)?\s+at",
    r"you\s+(?:can\s+)?see",
    r"as\s+you\s+see",
    r"notice\s+(?:how|here|that|this)",
    r"right\s+here",
    r"this\s+(?:version|example|one|side|diagram|chart|graph|table|slide|screen|model|setup|demo)",
    r"these\s+(?:two|three|four|examples|lines|boxes|steps|columns|panels|options)",
    r"on\s+the\s+(?:left|right)",
    r"left\s+side",
    r"right\s+side",
    r"side\s+by\s+side",
    r"before\s+and\s+after",
    r"like\s+(?:this|so)",
    r"shown\s+here",
    r"above",
    r"below",
    r"arrow",
    r"highlight",
    r"compare",
    r"comparison",
    r"diagram",
    r"chart",
    r"table",
    r"slide",
    r"step\s+(?:one|two|three|four|five|six|\d+)",
)


def build_visual_cue_regex(extra_terms: Optional[List[str]] = None) -> re.Pattern[str]:
    """Compile the generic deictic cue regex merged with optional per-library domain terms."""
    parts = list(DEFAULT_DEICTIC_CUES)
    for term in extra_terms or []:
        cleaned = str(term).strip()
        if cleaned:
            parts.append(re.escape(cleaned))
    return re.compile(r"\b(" + "|".join(parts) + r")\b", re.IGNORECASE)


VISUAL_CUE_RE = build_visual_cue_regex()


def _format_ts_url(source_url: str, sec: float) -> str:
    """Append YouTube timestamp parameter cleanly."""
    sep = "&" if "?" in source_url else "?"
    return f"{source_url}{sep}t={max(0, int(sec))}"


def _probe_image_dims(path: Path) -> Tuple[int, int]:
    """Read image width/height using ffprobe."""
    res = run_cmd(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(path)],
        timeout_sec=10,
    )
    if res.returncode == 0 and "x" in res.stdout.strip():
        w, h = res.stdout.strip().splitlines()[0].split("x", 1)
        return int(w), int(h)
    return 0, 0


def _probe_video_duration(path: Path) -> float:
    """Read media duration in seconds using ffprobe."""
    res = run_cmd(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        timeout_sec=15,
    )
    if res.returncode == 0 and res.stdout.strip():
        try:
            return float(res.stdout.strip())
        except ValueError:
            pass
    return 0.0


def fetch_storyboard_sheets(
    source: Dict[str, Any],
    ws: Path,
    tmp_dir: Path,
    sb_format: str = "sb0",
    force: bool = False,
) -> Optional[Dict[str, Any]]:
    """Download YouTube sb0 storyboard MHTML, extract sprite sheets, and write storyboard_index.json."""
    vid = source["id"]
    out_dir = ws / "corpus" / "visuals" / vid / "storyboard"
    idx_path = ws / "corpus" / "visuals" / vid / "storyboard_index.json"
    if not force and idx_path.exists():
        idx = read_json(idx_path)
        if idx.get("sheets") and all((ws / s["asset_path"]).exists() for s in idx["sheets"]):
            return idx

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    mhtml_path = tmp_dir / f"{vid}.mhtml"
    if mhtml_path.exists():
        mhtml_path.unlink()

    url = source["url"]
    downloaded = False
    for attempt in range(1, 3):
        res = run_cmd(
            [
                "yt-dlp",
                "--ignore-config",
                "--no-cache-dir",
                "--no-update",
                "--socket-timeout",
                "15",
                "-f",
                sb_format,
                "-o",
                str(mhtml_path),
                url,
            ],
            timeout_sec=60,
        )
        if res.returncode == 0 and mhtml_path.exists() and mhtml_path.stat().st_size > 0:
            downloaded = True
            break
        log("visuals", f"  {vid} storyboard attempt {attempt}/2 failed: {(res.stderr or res.stdout).strip()[:160]}")
        time.sleep(2 * attempt)

    if not downloaded:
        return None

    try:
        raw = mhtml_path.read_bytes()
        msg = email.message_from_bytes(raw)
        sheets: List[Dict[str, Any]] = []
        sheet_idx = 0
        for part in msg.walk():
            ctype = part.get_content_type()
            if not ctype.startswith("image/"):
                continue
            ext = ctype.split("/")[-1].lower().replace("jpeg", "jpg")
            fname = f"sheet_{sheet_idx:02d}.{ext}"
            fpath = out_dir / fname
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            fpath.write_bytes(payload)
            w, h = _probe_image_dims(fpath)
            sheets.append({
                "sheet_index": sheet_idx,
                "asset_path": f"corpus/visuals/{vid}/storyboard/{fname}",
                "asset_sha256": sha256_file(fpath),
                "width": w,
                "height": h,
                "bytes": fpath.stat().st_size,
            })
            sheet_idx += 1

        # Infer tile grid & approximate seconds per tile/sheet from sheet dimensions & duration
        dur = float(source.get("duration_seconds") or 0.0)
        if sheets and dur > 0:
            tile_w, tile_h = 320, 180
            cols = max(1, sheets[0]["width"] // tile_w) if sheets[0]["width"] >= tile_w else 1
            rows = max(1, sheets[0]["height"] // tile_h) if sheets[0]["height"] >= tile_h else 1
            per_sheet = cols * rows
            total_tiles = len(sheets) * per_sheet
            sec_per_tile = round(dur / max(1, total_tiles), 3)
            for s in sheets:
                t_start = round(s["sheet_index"] * per_sheet * sec_per_tile, 2)
                t_end = round(min(dur, (s["sheet_index"] + 1) * per_sheet * sec_per_tile), 2)
                s["grid"] = f"{cols}x{rows}"
                s["approx_start_sec"] = t_start
                s["approx_end_sec"] = t_end
        else:
            sec_per_tile = 0.0

        idx_doc = {
            "schema_version": "1.0.0",
            "source_id": vid,
            "storyboard_format": sb_format,
            "duration_seconds": dur,
            "sheet_count": len(sheets),
            "approx_sec_per_tile": sec_per_tile,
            "sheets": sheets,
        }
        write_json_atomic(idx_path, idx_doc)
        return idx_doc
    finally:
        if mhtml_path.exists():
            mhtml_path.unlink()


def _select_candidate_timestamps(
    duration_sec: float,
    chapters: List[Dict[str, Any]],
    cues: List[Dict[str, Any]],
    scene_times: List[float],
    min_spacing: float,
    max_frames: int,
    cue_regex: Optional[re.Pattern[str]] = None,
) -> List[Tuple[float, str, Optional[int]]]:
    """
    Merge chapter starts, visual/deictic transcript cue hits, and silent scene-change peaks
    into a deduplicated, budget-capped list of (timestamp_sec, trigger_reason, cue_index).
    """
    active_re = cue_regex or VISUAL_CUE_RE
    raw: List[Tuple[int, float, str, Optional[int]]] = []
    # Priority 1: chapter starts (+2s settle offset so transitions finish)
    for ch in chapters:
        t = min(max(0.5, float(ch.get("start_time", 0.0)) + 2.5), max(0.5, duration_sec - 1.5))
        cue_idx = _nearest_cue_index(cues, t)
        raw.append((1, round(t, 2), f"chapter:{ch.get('title', '')[:40]}", cue_idx))

    # Priority 2: deictic/visual transcript cues (use cue midpoint + slight lead for graphic reveal)
    for c in cues:
        txt = c.get("text", "")
        hits = active_re.findall(txt)
        if not hits:
            continue
        t = min(max(0.5, (float(c["start_sec"]) + float(c["end_sec"])) / 2.0 + 0.5), max(0.5, duration_sec - 1.0))
        prio = 2 if len(hits) >= 2 else 3
        raw.append((prio, round(t, 2), f"cue:{hits[0].lower()}", int(c["cue_index"])))

    # Priority 3: scene-change detections (catches silent before/after flashes)
    for st in scene_times:
        if 0.5 < st < max(1.0, duration_sec - 1.0):
            raw.append((4, round(st, 2), "scene_change", _nearest_cue_index(cues, st)))

    # Always include an opening anchor (~3s) and late anchor if video is long enough
    if duration_sec > 8:
        raw.append((1, 3.0, "opening", _nearest_cue_index(cues, 3.0)))
    if duration_sec > 60:
        end_t = max(10.0, duration_sec - 25.0)
        raw.append((3, round(end_t, 2), "late_summary", _nearest_cue_index(cues, end_t)))

    # Greedy priority selection enforcing min_spacing
    raw.sort(key=lambda x: (x[0], x[1]))
    chosen: List[Tuple[float, str, Optional[int]]] = []
    for _prio, t, reason, cidx in raw:
        if len(chosen) >= max_frames:
            break
        if all(abs(t - prev_t) >= min_spacing for prev_t, _, _ in chosen):
            chosen.append((t, reason, cidx))

    # Ensure even coverage of any long un-sampled gap (> 45s) if budget remains
    chosen.sort(key=lambda x: x[0])
    if len(chosen) < max_frames and duration_sec > 90:
        step = max(30.0, duration_sec / max(1, max_frames - len(chosen) + 1))
        t = step
        while t < duration_sec - 5.0 and len(chosen) < max_frames:
            if all(abs(t - prev_t) >= min_spacing for prev_t, _, _ in chosen):
                chosen.append((round(t, 2), "coverage_fill", _nearest_cue_index(cues, t)))
            t += step
    chosen.sort(key=lambda x: x[0])
    return chosen


def _nearest_cue_index(cues: List[Dict[str, Any]], t_sec: float) -> Optional[int]:
    """Return the cue index covering or closest to `t_sec`."""
    if not cues:
        return None
    for c in cues:
        if c["start_sec"] <= t_sec <= c["end_sec"]:
            return int(c["cue_index"])
    best = min(cues, key=lambda c: abs((c["start_sec"] + c["end_sec"]) / 2.0 - t_sec))
    return int(best["cue_index"])


def _detect_scene_changes(video_path: Path, threshold: float = 0.28, max_events: int = 80) -> List[float]:
    """Use ffmpeg showinfo + scene filter to collect high-delta visual transition timestamps."""
    res = run_cmd(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(video_path),
            "-vf",
            f"fps=1,select='gt(scene,{threshold})',showinfo",
            "-f",
            "null",
            "-",
        ],
        timeout_sec=90,
    )
    times: List[float] = []
    for line in (res.stderr or "").splitlines():
        m = re.search(r"pts_time:([0-9.]+)", line)
        if m:
            times.append(float(m.group(1)))
            if len(times) >= max_events:
                break
    return times


def _run_tesseract_hint(img_path: Path) -> str:
    """Run local tesseract OCR strictly as a searchable/verification hint (never sole truth)."""
    if not shutil.which("tesseract"):
        return ""
    res = run_cmd(["tesseract", str(img_path), "stdout", "--psm", "6", "-l", "eng"], timeout_sec=10)
    if res.returncode != 0:
        return ""
    cleaned = re.sub(r"\s+", " ", res.stdout).strip()
    return cleaned[:400]


def extract_keyframes_for_source(
    source: Dict[str, Any],
    ws: Path,
    tmp_dir: Path,
    policy: Dict[str, Any],
    force: bool = False,
) -> Dict[str, Any]:
    """Download temp video-only stream, extract crisp keyframes + OCR hints, and delete temp video."""
    vid = source["id"]
    vis_dir = ws / "corpus" / "visuals" / vid
    frames_dir = vis_dir / "frames"
    vindex_path = vis_dir / "visual_index.json"
    if not force and vindex_path.exists():
        vi = read_json(vindex_path)
        if vi.get("keyframes") and all((ws / k["asset_path"]).exists() for k in vi["keyframes"]):
            return vi

    frames_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    max_h = int(policy.get("max_temp_height", 480))
    max_w = int(policy.get("keyframe_max_width", 1280))
    jpeg_q = int(policy.get("jpeg_quality", 4))
    max_frames = int(policy.get("max_keyframes_per_video", 48))
    min_spacing = float(policy.get("min_frame_spacing_sec", 5.0))
    scene_thresh = float(policy.get("scene_threshold", 0.28))
    ocr_enabled = bool(policy.get("ocr_enabled", True))
    keep_temp = bool(policy.get("keep_temp_video", False))

    # Load chapters and cues if available
    ch_path = vis_dir / "chapters.json"
    chapters = read_json(ch_path).get("chapters", []) if ch_path.exists() else []
    cues: List[Dict[str, Any]] = []
    if source.get("cues_path") and (ws / source["cues_path"]).exists():
        cues = read_json(ws / source["cues_path"]).get("cues", [])

    # Prefer avc1/vp9/mp4 video-only stream <= max_h for fast decode & compact temp transfer
    temp_stem = tmp_dir / f"{vid}.%(ext)s"
    fmt_sel = f"bestvideo[height<={max_h}][ext=mp4]/bestvideo[height<={max_h}]/best[height<={max_h}]"
    video_path: Optional[Path] = None
    try:
        for attempt in range(1, 3):
            for stale in tmp_dir.glob(f"{vid}.*"):
                if stale.suffix != ".mhtml":
                    stale.unlink(missing_ok=True)
            res = run_cmd(
                [
                    "yt-dlp",
                    "--ignore-config",
                    "--no-cache-dir",
                    "--no-update",
                    "--socket-timeout",
                    "15",
                    "-f",
                    fmt_sel,
                    "-o",
                    str(temp_stem),
                    source["url"],
                ],
                timeout_sec=180,
            )
            matches = [p for p in tmp_dir.glob(f"{vid}.*") if p.suffix in (".mp4", ".webm", ".mkv")]
            if res.returncode == 0 and matches:
                video_path = matches[0]
                break
            log("visuals", f"  {vid} temp video attempt {attempt}/2 failed: {(res.stderr or res.stdout).strip()[:160]}")
            time.sleep(2 * attempt)

        if not video_path or not video_path.exists():
            raise RuntimeError(f"Failed downloading temp video stream for {vid}")

        dur = _probe_video_duration(video_path) or float(source.get("duration_seconds") or 0.0)
        scene_times = _detect_scene_changes(video_path, threshold=scene_thresh)
        cue_re = build_visual_cue_regex(policy.get("cue_terms"))
        # Scale max_frames slightly for long courses (>20 min) while respecting safety cap
        eff_max = min(90, max(max_frames, int(math.ceil(dur / 30.0)))) if dur > 900 else max_frames
        targets = _select_candidate_timestamps(
            dur,
            chapters,
            cues,
            scene_times,
            min_spacing=min_spacing,
            max_frames=eff_max,
            cue_regex=cue_re,
        )

        # Clear stale keyframes on force rebuild
        if force:
            for old_f in frames_dir.glob("kf_*.jpg"):
                old_f.unlink()

        keyframes: List[Dict[str, Any]] = []
        for idx, (t_sec, reason, cue_idx) in enumerate(targets, start=1):
            fname = f"kf_{idx:03d}_{int(round(t_sec)):05d}s.jpg"
            fpath = frames_dir / fname
            res = run_cmd(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    f"{t_sec:.2f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale='min({max_w},iw)':-2",
                    "-q:v",
                    str(jpeg_q),
                    str(fpath),
                ],
                timeout_sec=20,
            )
            if res.returncode != 0 or not fpath.exists():
                continue
            w, h = _probe_image_dims(fpath)
            ocr_hint = _run_tesseract_hint(fpath) if ocr_enabled else ""
            keyframes.append({
                "frame_index": idx,
                "asset_path": f"corpus/visuals/{vid}/frames/{fname}",
                "asset_sha256": sha256_file(fpath),
                "frame_source": "keyframe",
                "timestamp_sec": round(t_sec, 2),
                "timestamp_url": _format_ts_url(source["url"], t_sec),
                "cue_index": cue_idx,
                "trigger": reason,
                "width": w,
                "height": h,
                "bytes": fpath.stat().st_size,
                "ocr_text_hint": ocr_hint,
            })

        total_bytes = sum(k["bytes"] for k in keyframes)
        vi = {
            "schema_version": "1.0.0",
            "source_id": vid,
            "source_url": source["url"],
            "duration_seconds": round(dur, 2),
            "temp_stream_height": max_h,
            "temp_video_deleted": not keep_temp,
            "scene_changes_detected": len(scene_times),
            "keyframe_count": len(keyframes),
            "total_keyframe_bytes": total_bytes,
            "keyframes": keyframes,
        }
        write_json_atomic(vindex_path, vi)
        return vi
    finally:
        if not keep_temp and video_path and video_path.exists():
            video_path.unlink(missing_ok=True)
        # Also clean any stray partial download fragments for this video
        if not keep_temp:
            for stray in tmp_dir.glob(f"{vid}.*"):
                if stray.suffix != ".mhtml":
                    stray.unlink(missing_ok=True)


def build_pair_strip(
    ws: Path,
    source_id: str,
    before_rel: str,
    after_rel: str,
    out_name: str,
    max_height: int = 540,
) -> Dict[str, Any]:
    """Stitch two frames side-by-side (before | after) via ffmpeg hstack for visual-diff inspection."""
    b_path = ws / before_rel
    a_path = ws / after_rel
    if not b_path.exists() or not a_path.exists():
        raise FileNotFoundError(f"Missing pair frame(s): {before_rel}, {after_rel}")
    out_rel = f"corpus/visuals/{source_id}/frames/{out_name}"
    out_path = ws / out_rel
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = run_cmd(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(b_path),
            "-i",
            str(a_path),
            "-filter_complex",
            f"[0:v]scale=-2:{max_height}[l];[1:v]scale=-2:{max_height}[r];[l][r]hstack=inputs=2",
            "-q:v",
            "4",
            str(out_path),
        ],
        timeout_sec=20,
    )
    if res.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"ffmpeg hstack failed: {res.stderr}")
    return {
        "asset_path": out_rel,
        "asset_sha256": sha256_file(out_path),
        "bytes": out_path.stat().st_size,
    }


def extract_all_visuals(
    slug: str,
    only_ids: Optional[List[str]] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Run Tier 1 storyboard and optional Tier 2 keyframe extraction across catalog sources."""
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    policy = cfg.get("visual_policy") or {"mode": "none"}
    mode = policy.get("mode", "none")
    if mode == "none":
        log("visuals", "visual_policy.mode is 'none'; skipping visual acquisition.")
        return {"mode": "none", "processed": 0}

    catalog_path = ws / "corpus" / "catalog.json"
    if not catalog_path.exists():
        raise SystemExit(f"[error] Missing {catalog_path}. Run discover and fetch first.")
    catalog = read_json(catalog_path)
    sources = catalog.get("sources", [])
    tmp_dir = paths["base"] / "tmp_media"
    target_set = set(only_ids) if only_ids else None

    stats = {"mode": mode, "storyboard_ok": 0, "keyframes_ok": 0, "failed": []}
    total = len(sources)
    for idx, src in enumerate(sources, start=1):
        vid = src["id"]
        if target_set and vid not in target_set:
            continue
        if src.get("fetch_status") not in ("fetched", "partial"):
            log("visuals", f"[{idx}/{total}] {vid}: skipping (fetch_status={src.get('fetch_status')})")
            continue

        log("visuals", f"[{idx}/{total}] {vid}: extracting storyboard ({policy.get('storyboard_format', 'sb0')})...")
        sb = fetch_storyboard_sheets(src, ws=ws, tmp_dir=tmp_dir, sb_format=policy.get("storyboard_format", "sb0"), force=force)
        if sb:
            stats["storyboard_ok"] += 1
            src["storyboard_index_path"] = f"corpus/visuals/{vid}/storyboard_index.json"
            src["storyboard_sheet_count"] = sb["sheet_count"]
            log("visuals", f"  storyboard OK: {sb['sheet_count']} sheets (~{sb['approx_sec_per_tile']}s/tile)")
        else:
            log("visuals", f"  storyboard unavailable for {vid}")

        if mode == "storyboard_plus_keyframes":
            log("visuals", f"[{idx}/{total}] {vid}: extracting targeted keyframes (<= {policy.get('max_temp_height', 480)}p temp MP4)...")
            try:
                vi = extract_keyframes_for_source(src, ws=ws, tmp_dir=tmp_dir, policy=policy, force=force)
                stats["keyframes_ok"] += 1
                src["visual_index_path"] = f"corpus/visuals/{vid}/visual_index.json"
                src["keyframe_count"] = vi["keyframe_count"]
                mb = vi["total_keyframe_bytes"] / (1024 * 1024)
                log("visuals", f"  keyframes OK: {vi['keyframe_count']} frames ({mb:.2f} MB), scenes={vi['scene_changes_detected']}, temp_deleted={vi['temp_video_deleted']}")
            except Exception as exc:
                stats["failed"].append({"id": vid, "error": str(exc)})
                log("visuals", f"  ERROR extracting keyframes for {vid}: {exc}")

    # Clean empty tmp_media dir after batch completes
    if tmp_dir.exists() and not any(tmp_dir.iterdir()):
        tmp_dir.rmdir()
    write_json_atomic(catalog_path, catalog)
    log("visuals", f"Summary: {stats}")
    return stats


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Extract storyboards and targeted keyframes for visual frameworks")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--ids", default="", help="Optional comma-separated subset of source IDs")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    only_ids = [s.strip() for s in args.ids.split(",") if s.strip()] or None
    extract_all_visuals(args.slug, only_ids=only_ids, force=args.force)


if __name__ == "__main__":
    main()
