"""
Stage 2: Repeatable YouTube channel discovery & manifest freezing.

Enumerates channel /videos (or configured tabs), verifies canonical channel_id
ownership, fetches per-video upload timestamps rather than trusting flat-playlist
dates, cross-checks YouTube RSS, checks past the date boundary, freezes scope in
corpus/catalog.json, and writes corpus/source-reconciliation.md.
"""

from __future__ import annotations

import argparse
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import (
    get_build_paths,
    log,
    parse_utc_iso,
    read_json,
    run_cmd,
    utc_now_iso,
    write_json_atomic,
    write_text_atomic,
)


def resolve_channel_id(source_url: str, configured_id: str = "") -> str:
    """Resolve the canonical UC... channel ID from YouTube channel page HTML."""
    if configured_id and configured_id.startswith("UC"):
        return configured_id
    req = urllib.request.Request(source_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        html = resp.read().decode("utf-8", "ignore")
    m = re.search(r'"externalId":"(UC[^"]+)"', html) or re.search(r"channel_id=(UC[^\"&]+)", html)
    if not m:
        raise SystemExit(f"[error] Could not resolve canonical channel_id from {source_url}")
    return m.group(1)


def fetch_rss_dates(channel_id: str) -> Dict[str, Dict[str, str]]:
    """Fetch the 15 most recent uploads from YouTube RSS as a timestamp cross-check."""
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    req = urllib.request.Request(rss_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_bytes = resp.read()
    root = ET.fromstring(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    out: Dict[str, Dict[str, str]] = {}
    for entry in root.findall("a:entry", ns):
        vid_el = entry.find("yt:videoId", ns)
        pub_el = entry.find("a:published", ns)
        title_el = entry.find("a:title", ns)
        if vid_el is not None and pub_el is not None:
            out[vid_el.text.strip()] = {
                "published_utc": pub_el.text.strip(),
                "title": (title_el.text or "").strip() if title_el is not None else "",
            }
    return out


def flat_list_tab(channel_url: str, tab: str, max_items: int = 200) -> List[Dict[str, Any]]:
    """List video IDs and titles on a channel tab quickly via yt-dlp --flat-playlist."""
    tab_url = channel_url.rstrip("/") + f"/{tab}"
    cmd = [
        "yt-dlp",
        "--ignore-config",
        "--no-cache-dir",
        "--no-update",
        "--flat-playlist",
        "--playlist-end",
        str(max_items),
        "--socket-timeout",
        "12",
        "--print",
        "%(playlist_index)s\t%(id)s\t%(duration)s\t%(title)s",
        tab_url,
    ]
    res = run_cmd(cmd, timeout_sec=60)
    if res.returncode != 0 and not res.stdout.strip():
        raise SystemExit(f"[error] Failed flat-playlist on {tab_url}: {res.stderr.strip()}")
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for line in res.stdout.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        idx_s, vid, dur_s, title = parts
        vid = vid.strip()
        if not vid or vid in seen:
            continue
        seen.add(vid)
        try:
            dur = float(dur_s) if dur_s not in ("NA", "", "None") else None
        except ValueError:
            dur = None
        rows.append(
            {
                "playlist_index": int(idx_s) if idx_s.isdigit() else len(rows) + 1,
                "id": vid,
                "duration_seconds": dur,
                "title": title.strip(),
                "tab": tab,
            }
        )
    return rows


def inspect_video_metadata(video_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """
    Fetch exact upload_date, timestamp, channel_id, duration, and caption availability
    for a bounded batch of video IDs without downloading video or captions.
    """
    if not video_ids:
        return {}
    urls = [f"https://www.youtube.com/watch?v={vid}" for vid in video_ids]
    fmt = (
        "%(id)s\t%(channel_id)s\t%(upload_date)s\t%(timestamp)s\t"
        "%(duration)s\t%(subtitles.en.0.ext)s\t%(subtitles.en-GB.0.ext)s\t%(automatic_captions.en.0.ext)s\t%(title)s"
    )
    cmd = [
        "yt-dlp",
        "--ignore-config",
        "--no-cache-dir",
        "--no-update",
        "--skip-download",
        "--simulate",
        "--socket-timeout",
        "10",
        "--retries",
        "2",
        "--extractor-retries",
        "2",
        "--print",
        fmt,
        *urls,
    ]
    res = run_cmd(cmd, timeout_sec=max(45, len(video_ids) * 8))
    results: Dict[str, Dict[str, Any]] = {}
    for line in res.stdout.splitlines():
        parts = line.split("\t", 8)
        if len(parts) < 9:
            continue
        vid, ch_id, udate, ts_s, dur_s, sub_ext, sub_gb_ext, auto_ext, title = parts
        ts_utc = None
        if ts_s not in ("NA", "", "None"):
            try:
                ts_utc = datetime.fromtimestamp(int(float(ts_s)), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                ts_utc = None
        elif udate not in ("NA", "", "None") and len(udate) == 8 and udate.isdigit():
            ts_utc = f"{udate[:4]}-{udate[4:6]}-{udate[6:8]}T00:00:00Z"
        date_iso = f"{udate[:4]}-{udate[4:6]}-{udate[6:8]}" if len(udate) == 8 and udate.isdigit() else None
        try:
            dur = float(dur_s) if dur_s not in ("NA", "", "None") else None
        except ValueError:
            dur = None
        has_manual = any(x not in ("NA", "", "None") for x in (sub_ext, sub_gb_ext))
        results[vid.strip()] = {
            "id": vid.strip(),
            "channel_id": ch_id.strip(),
            "upload_date": date_iso,
            "upload_timestamp_utc": ts_utc,
            "duration_seconds": dur,
            "has_en_manual_meta": has_manual,
            "has_en_auto_meta": auto_ext not in ("NA", "", "None"),
            "title": title.strip(),
        }
    return results


def infer_series(
    title: str,
    upload_date: str,
    series_rules: Optional[List[Dict[str, str]]] = None,
) -> str:
    """
    Assign a series label using optional configured `series_rules` in framework.json.
    Each rule may specify `match_contains` (case-insensitive substring), optional
    `upload_date` (exact YYYY-MM-DD), and `series` (format template accepting {date}/{year}).
    Falls back cleanly to `videos-<upload_date>` or `channel-videos`.
    """
    low_title = title.lower()
    year = upload_date[:4] if upload_date else ""
    for rule in series_rules or []:
        needle = str(rule.get("match_contains", "")).lower()
        req_date = str(rule.get("upload_date", "")).strip()
        label = str(rule.get("series", "")).strip()
        if not label:
            continue
        if req_date and req_date != upload_date:
            continue
        if needle and needle not in low_title:
            continue
        return label.format(date=upload_date, year=year).strip("-")
    return f"videos-{upload_date}" if upload_date else "channel-videos"


def discover_youtube_channel(slug: str, max_scan: int = 120, boundary_buffer: int = 8) -> Dict[str, Any]:
    """
    Discover eligible channel videos inside the frozen window and reconcile with
    any expected ID set and existing catalog entries.
    """
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    catalog_path = ws / "corpus" / "catalog.json"

    if cfg["adapter"] == "local_transcripts":
        raise SystemExit("[error] discover_youtube is for youtube_channel adapter. Use fetch directly for local_transcripts.")

    source_url = cfg["source_url"]
    channel_id = resolve_channel_id(source_url, cfg.get("channel_id", ""))
    cfg["channel_id"] = channel_id
    write_json_atomic(paths["config"], cfg)
    log("discover", f"Resolved canonical channel_id={channel_id} for {source_url}")

    rss_map = fetch_rss_dates(channel_id)
    log("discover", f"Fetched YouTube RSS cross-check ({len(rss_map)} recent entries)")

    window = cfg["window"]
    since_dt = parse_utc_iso(window["since_utc"]) if window.get("since_utc") else None
    until_dt = parse_utc_iso(window["until_utc"]) if window.get("until_utc") else None

    # Inspect explicit curated video list directly when window.mode == "all" and expected_source_ids are provided,
    # avoiding full flat-playlist scans on 1,000+ video back-catalogs while still verifying channel ownership & dates.
    expected_curated = cfg.get("expected_source_ids") or []
    all_candidates: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    if window.get("mode") == "all" and expected_curated:
        log("discover", f"Curated mode: inspecting {len(expected_curated)} configured source IDs directly...")
        for idx, vid in enumerate(expected_curated, start=1):
            vid = vid.strip()
            if vid and vid not in seen_ids:
                seen_ids.add(vid)
                all_candidates.append({"playlist_index": idx, "id": vid, "duration_seconds": None, "title": "", "tab": "curated"})
    else:
        for tab in cfg.get("include_tabs", ["videos"]):
            log("discover", f"Listing /{tab} tab (up to {max_scan} items)...")
            tab_items = flat_list_tab(source_url, tab, max_items=max_scan)
            for item in tab_items:
                if item["id"] not in seen_ids:
                    seen_ids.add(item["id"])
                    all_candidates.append(item)
        log("discover", f"Enumerated {len(all_candidates)} unique candidates across {cfg.get('include_tabs')}")

    # Inspect metadata in bounded chunks; stop once boundary_buffer consecutive old items appear
    meta_map: Dict[str, Dict[str, Any]] = {}
    consecutive_old = 0
    chunk_size = 10
    for start in range(0, len(all_candidates), chunk_size):
        batch = all_candidates[start : start + chunk_size]
        ids = [b["id"] for b in batch]
        log("discover", f"Inspecting metadata [{start + 1}..{start + len(ids)} / {len(all_candidates)}]")
        batch_meta = inspect_video_metadata(ids)
        meta_map.update(batch_meta)

        if since_dt is not None:
            for vid in ids:
                m = batch_meta.get(vid)
                if not m or not m.get("upload_timestamp_utc"):
                    consecutive_old = 0
                    continue
                pub_dt = parse_utc_iso(m["upload_timestamp_utc"])
                if pub_dt < since_dt:
                    consecutive_old += 1
                else:
                    consecutive_old = 0
            if consecutive_old >= boundary_buffer:
                log("discover", f"Reached {consecutive_old} consecutive pre-window items; stopping scan.")
                break

    # Preserve existing fetch/extract metadata when resuming or updating
    existing_by_id: Dict[str, Dict[str, Any]] = {}
    if catalog_path.exists():
        old_cat = read_json(catalog_path)
        for row in old_cat.get("sources", []):
            existing_by_id[row["id"]] = row

    included: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    unresolved: List[Dict[str, Any]] = []

    for cand in all_candidates:
        vid = cand["id"]
        if vid not in meta_map:
            # Items beyond the stopped scan boundary aren't unresolved unless inside scanned prefix
            continue
        meta = meta_map[vid]
        if meta["channel_id"] != channel_id:
            excluded.append({
                "id": vid,
                "title": meta["title"],
                "date": meta.get("upload_date"),
                "channel_id": meta.get("channel_id"),
                "reason": f"channel_mismatch ({meta.get('channel_id')} != {channel_id})",
            })
            continue
        ts_str = meta.get("upload_timestamp_utc")
        if not ts_str:
            unresolved.append({"id": vid, "title": meta["title"], "reason": "unresolved_date"})
            continue

        # Cross-check exact RSS timestamp when present (RSS preserves exact second vs yt-dlp midnight fallback)
        if vid in rss_map:
            rss_ts = rss_map[vid]["published_utc"]
            ts_str = rss_ts
            meta["upload_timestamp_utc"] = rss_ts
            meta["upload_date"] = rss_ts[:10]

        pub_dt = parse_utc_iso(ts_str)
        in_window = True
        if since_dt is not None and pub_dt < since_dt:
            in_window = False
        if until_dt is not None and pub_dt >= until_dt:
            in_window = False

        if not in_window:
            excluded.append({
                "id": vid,
                "title": meta["title"],
                "date": meta.get("upload_date"),
                "upload_timestamp_utc": ts_str,
                "channel_id": channel_id,
                "reason": "outside_frozen_window",
            })
            continue

        prev = existing_by_id.get(vid, {})
        row = {
            "id": vid,
            "kind": "video",
            "channel_id": channel_id,
            "series": infer_series(
                meta["title"],
                meta.get("upload_date") or "",
                series_rules=cfg.get("series_rules"),
            ),
            "title": meta["title"],
            "url": f"https://www.youtube.com/watch?v={vid}",
            "date": meta.get("upload_date") or "",
            "upload_timestamp_utc": ts_str,
            "recording_date": prev.get("recording_date"),
            "duration_seconds": meta.get("duration_seconds"),
            "word_count": prev.get("word_count"),
            "cue_count": prev.get("cue_count"),
            "local_path": prev.get("local_path"),
            "cues_path": prev.get("cues_path"),
            "raw_caption_path": prev.get("raw_caption_path"),
            "caption_type": prev.get("caption_type"),
            "caption_lang": prev.get("caption_lang"),
            "caption_format": prev.get("caption_format"),
            "raw_sha256": prev.get("raw_sha256"),
            "clean_sha256": prev.get("clean_sha256"),
            "fetch_status": prev.get("fetch_status", "pending"),
            "gap_reason": prev.get("gap_reason"),
            "retryable": prev.get("retryable"),
            "extract_status": prev.get("extract_status", "pending"),
            "advertised_en_manual": meta["has_en_manual_meta"],
            "advertised_en_auto": meta["has_en_auto_meta"],
        }
        included.append(row)

    if unresolved:
        report_path = paths["reports"] / "unresolved_discovery.json"
        write_json_atomic(report_path, unresolved)
        raise SystemExit(
            f"[error] {len(unresolved)} candidates had unresolved dates. See {report_path} before continuing."
        )

    # Reconcile against expected_source_ids if configured
    expected = cfg.get("expected_source_ids") or []
    actual_ids = [r["id"] for r in included]
    missing_expected = [i for i in expected if i not in set(actual_ids)]
    unexpected_new = [i for i in actual_ids if expected and i not in set(expected)]
    if expected:
        log(
            "discover",
            f"Expected ID reconciliation: expected={len(expected)} actual={len(actual_ids)} missing={missing_expected} extra={unexpected_new}",
        )

    # Write raw TSV list & canonical catalog.json
    tsv_lines = [
        f"{r['id']}\t{r['date']}\t{r['duration_seconds']}\t{r['title']}\t{r['url']}"
        for r in included
    ]
    write_text_atomic(ws / "corpus" / "raw-url-lists" / "youtube-videos.tsv", "\n".join(tsv_lines) + ("\n" if tsv_lines else ""))

    catalog = {
        "schema_version": "1.0.0",
        "slug": slug,
        "channel_id": channel_id,
        "frozen_at_utc": utc_now_iso(),
        "window": window,
        "sources": included,
        "excluded": excluded,
        "expected_reconciliation": {
            "expected_count": len(expected),
            "actual_count": len(included),
            "missing_expected": missing_expected,
            "unexpected_new": unexpected_new,
        },
    }
    write_json_atomic(catalog_path, catalog)

    # Write human-readable corpus/source-reconciliation.md
    rec_lines = [
        "# Source Reconciliation",
        "",
        f"- **Channel URL:** `{source_url}` (canonical `channel_id`: `{channel_id}`)",
        f"- **Included tabs:** `{', '.join(cfg.get('include_tabs', ['videos']))}` (Shorts and Live excluded)",
        f"- **Frozen window:** `[{window.get('since_utc')}, {window.get('until_utc')})` (`as_of_utc`: `{window.get('as_of_utc')}`)",
        f"- **Included sources:** {len(included)}",
        f"- **Excluded boundary/non-matching items scanned:** {len(excluded)}",
        "",
    ]
    if expected:
        rec_lines.extend([
            "## Expected Inventory Check",
            f"- Expected set size: {len(expected)}",
            f"- Actual in-window set size: {len(actual_ids)}",
            f"- Missing from actual: `{missing_expected}`",
            f"- Unexpected additions: `{unexpected_new}`",
            "",
        ])
    rec_lines.extend([
        "## Excluded Items (Not Ingested)",
        "",
        "| ID | Date | Reason | Title |",
        "|---|---|---|---|",
    ])
    for ex in excluded:
        rec_lines.append(f"| `{ex['id']}` | `{ex.get('date') or 'NA'}` | `{ex['reason']}` | {ex.get('title', '').replace('|', '/')} |")
    rec_lines.append("")
    write_text_atomic(ws / "corpus" / "source-reconciliation.md", "\n".join(rec_lines))

    log("discover", f"Discovered {len(included)} in-window videos, excluded {len(excluded)}. Wrote catalog.json and source-reconciliation.md.")
    return catalog


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Discover YouTube channel videos within frozen window")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--max-scan", type=int, default=120)
    parser.add_argument("--boundary-buffer", type=int, default=8)
    args = parser.parse_args(argv)
    discover_youtube_channel(args.slug, max_scan=args.max_scan, boundary_buffer=args.boundary_buffer)


if __name__ == "__main__":
    main()
