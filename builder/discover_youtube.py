"""
Stage 2: Repeatable YouTube channel discovery & manifest freezing.

Supports single-channel and multi-channel configurations, optional non-destructive
candidate listing (`--list-candidates`), per-channel canonical ownership checks and
`boundary_buffer` stopping, RSS timestamp cross-checking, frozen scope in
corpus/catalog.json, and corpus/source-reconciliation.md.
"""

from __future__ import annotations

import argparse
import html
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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


def _get_configured_channels(cfg: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Normalize single-channel and multi-channel framework.json configs into a list of
    channel specs. Returns (channel_specs, is_multi_channel).
    """
    default_tabs = cfg.get("include_tabs") or ["videos"]
    if cfg.get("channels"):
        specs: List[Dict[str, Any]] = []
        for entry in cfg["channels"]:
            specs.append({
                "source_url": str(entry["source_url"]).rstrip("/"),
                "label": str(entry.get("label") or "").strip(),
                "channel_handle": str(entry.get("channel_handle") or "").strip(),
                "channel_id": str(entry.get("channel_id") or "").strip(),
                "include_tabs": list(entry.get("include_tabs") or default_tabs),
                "expected_source_ids": [str(x).strip() for x in (entry.get("expected_source_ids") or []) if str(x).strip()],
            })
        return specs, True
    return ([{
        "source_url": str(cfg["source_url"]).rstrip("/"),
        "label": str(cfg.get("channel_handle") or "").strip(),
        "channel_handle": str(cfg.get("channel_handle") or "").strip(),
        "channel_id": str(cfg.get("channel_id") or "").strip(),
        "include_tabs": list(default_tabs),
        "expected_source_ids": [str(x).strip() for x in (cfg.get("expected_source_ids") or []) if str(x).strip()],
    }], False)


def _slugify_label(label: str) -> str:
    """Convert a channel label or handle into a safe lowercase series prefix."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return cleaned or "channel"


def resolve_channel_meta(source_url: str, configured_id: str = "", configured_label: str = "") -> Tuple[str, str]:
    """Resolve the canonical UC... channel ID and human-readable label from YouTube HTML."""
    if configured_id and configured_id.startswith("UC") and configured_label:
        return configured_id, configured_label
    req = urllib.request.Request(source_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        page_html = resp.read().decode("utf-8", "ignore")
    ch_id = configured_id
    if not (ch_id and ch_id.startswith("UC")):
        m = re.search(r'"externalId":"(UC[^"]+)"', page_html) or re.search(r"channel_id=(UC[^\"&]+)", page_html)
        if not m:
            raise SystemExit(f"[error] Could not resolve canonical channel_id from {source_url}")
        ch_id = m.group(1)
    label = configured_label
    if not label:
        tm = (
            re.search(r'<meta property="og:title" content="([^"]+)"', page_html)
            or re.search(r'<meta itemprop="name" content="([^"]+)"', page_html)
            or re.search(r'"channelMetadataRenderer":\{"title":"([^"]+)"', page_html)
        )
        if tm:
            label = html.unescape(tm.group(1)).strip()
    if not label:
        label = source_url.rstrip("/").rsplit("/", 1)[-1]
    return ch_id, label


def resolve_channel_id(source_url: str, configured_id: str = "") -> str:
    """Resolve the canonical UC... channel ID from YouTube channel page HTML."""
    ch_id, _ = resolve_channel_meta(source_url, configured_id=configured_id)
    return ch_id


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
    channel_label: str = "",
) -> str:
    """
    Assign a series label using optional configured `series_rules` in framework.json.
    Each rule may specify `match_contains` (case-insensitive substring), optional
    `upload_date` (exact YYYY-MM-DD), and `series` (format template accepting {date}/{year}).
    Falls back cleanly to `<channel>-<upload_date>` (multi-channel), `videos-<upload_date>`,
    or `channel-videos`.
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
    if channel_label:
        prefix = _slugify_label(channel_label)
        return f"{prefix}-{upload_date}" if upload_date else prefix
    return f"videos-{upload_date}" if upload_date else "channel-videos"


def list_channel_candidates(slug: str, max_scan: int = 120) -> Dict[str, Any]:
    """
    Non-destructively list recent video candidates across all configured channels into
    .build/<slug>/reports/candidates.json and candidates.md for relevance curation.
    """
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    if cfg["adapter"] == "local_transcripts":
        raise SystemExit("[error] discover --list-candidates is for youtube_channel adapter.")

    ch_specs, _ = _get_configured_channels(cfg)
    candidates: List[Dict[str, Any]] = []
    channel_summaries: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()

    for idx, ch in enumerate(ch_specs, start=1):
        ch_url = ch["source_url"]
        ch_id, ch_label = resolve_channel_meta(ch_url, ch.get("channel_id", ""), ch.get("label", ""))
        log("discover", f"[candidates {idx}/{len(ch_specs)}] {ch_label} ({ch_id}) from {ch_url}")
        ch_count = 0
        for tab in ch.get("include_tabs") or ["videos"]:
            log("discover", f"  Listing /{tab} tab (up to {max_scan} items)...")
            items = flat_list_tab(ch_url, tab, max_items=max_scan)
            for item in items:
                vid = item["id"]
                if vid in seen_ids:
                    continue
                seen_ids.add(vid)
                ch_count += 1
                candidates.append({
                    **item,
                    "channel_id": ch_id,
                    "channel_label": ch_label,
                    "source_url": ch_url,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                })
        channel_summaries.append({
            "channel_id": ch_id,
            "label": ch_label,
            "source_url": ch_url,
            "include_tabs": ch.get("include_tabs") or ["videos"],
            "candidate_count": ch_count,
        })

    report = {
        "schema_version": "1.0.0",
        "slug": slug,
        "scanned_at_utc": utc_now_iso(),
        "max_scan_per_tab": max_scan,
        "channels": channel_summaries,
        "candidates": candidates,
    }
    json_path = paths["reports"] / "candidates.json"
    md_path = paths["reports"] / "candidates.md"
    write_json_atomic(json_path, report)

    md_lines = [
        f"# Candidate Videos ({slug})",
        "",
        f"Scanned at `{report['scanned_at_utc']}` (`max_scan={max_scan}` per tab). Total unique candidates: **{len(candidates)}**.",
        "",
    ]
    for ch in channel_summaries:
        md_lines.extend([
            f"## {ch['label']} (`{ch['channel_id']}` — {ch['candidate_count']} videos)",
            "",
            "| ID | Duration (s) | Tab | Title |",
            "|---|---:|---|---|",
        ])
        for c in candidates:
            if c["channel_id"] != ch["channel_id"]:
                continue
            dur = int(c["duration_seconds"]) if c.get("duration_seconds") is not None else "NA"
            title_safe = c["title"].replace("|", "/")
            md_lines.append(f"| `{c['id']}` | `{dur}` | `{c['tab']}` | {title_safe} |")
        md_lines.append("")
    write_text_atomic(md_path, "\n".join(md_lines))
    log("discover", f"Wrote {len(candidates)} candidates across {len(channel_summaries)} channel(s) to {json_path} and {md_path}")
    return report


def discover_youtube_channel(slug: str, max_scan: int = 120, boundary_buffer: int = 8) -> Dict[str, Any]:
    """
    Discover eligible videos across one or more configured YouTube channels inside the
    frozen window, verifying per-channel ownership and writing catalog.json + source-reconciliation.md.
    """
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    catalog_path = ws / "corpus" / "catalog.json"

    if cfg["adapter"] == "local_transcripts":
        raise SystemExit("[error] discover_youtube is for youtube_channel adapter. Use fetch directly for local_transcripts.")

    ch_specs, is_multi = _get_configured_channels(cfg)
    window = cfg["window"]
    since_dt = parse_utc_iso(window["since_utc"]) if window.get("since_utc") else None
    until_dt = parse_utc_iso(window["until_utc"]) if window.get("until_utc") else None

    resolved_channels: List[Dict[str, Any]] = []
    rss_by_channel: Dict[str, Dict[str, Dict[str, str]]] = {}
    channel_label_by_id: Dict[str, str] = {}

    for idx, ch in enumerate(ch_specs, start=1):
        ch_id, ch_label = resolve_channel_meta(ch["source_url"], ch.get("channel_id", ""), ch.get("label", ""))
        ch["channel_id"] = ch_id
        ch["label"] = ch_label
        resolved_channels.append(ch)
        channel_label_by_id[ch_id] = ch_label
        log("discover", f"[{idx}/{len(ch_specs)}] Resolved channel_id={ch_id} label='{ch_label}' for {ch['source_url']}")
        try:
            rss_map = fetch_rss_dates(ch_id)
            rss_by_channel[ch_id] = rss_map
            log("discover", f"  Fetched YouTube RSS cross-check ({len(rss_map)} recent entries)")
        except Exception as exc:
            rss_by_channel[ch_id] = {}
            log("discover", f"  WARNING: RSS cross-check failed for {ch_id} ({exc}); relying on yt-dlp timestamps.")

    if is_multi:
        updated_cfg_channels = []
        for ch in resolved_channels:
            entry: Dict[str, Any] = {
                "source_url": ch["source_url"],
                "label": ch["label"],
                "channel_id": ch["channel_id"],
                "include_tabs": ch["include_tabs"],
            }
            if ch.get("channel_handle"):
                entry["channel_handle"] = ch["channel_handle"]
            if ch.get("expected_source_ids"):
                entry["expected_source_ids"] = ch["expected_source_ids"]
            updated_cfg_channels.append(entry)
        cfg["channels"] = updated_cfg_channels
    else:
        cfg["channel_id"] = resolved_channels[0]["channel_id"]
    write_json_atomic(paths["config"], cfg)

    allowed_channel_ids: Set[str] = {ch["channel_id"] for ch in resolved_channels}
    top_level_expected = [str(x).strip() for x in (cfg.get("expected_source_ids") or []) if str(x).strip()]
    any_channel_expected = any(bool(ch.get("expected_source_ids")) for ch in resolved_channels)

    scan_groups: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    chunk_size = 10

    if window.get("mode") == "all" and (top_level_expected or any_channel_expected):
        # Curated per-channel lists enforce strict ownership against that channel's UC... ID
        for ch in resolved_channels:
            ch_exp = ch.get("expected_source_ids") or []
            if not ch_exp:
                continue
            log("discover", f"Curated mode for '{ch['label']}': inspecting {len(ch_exp)} configured source IDs directly...")
            cands = []
            for idx, vid in enumerate(ch_exp, start=1):
                if vid and vid not in seen_ids:
                    seen_ids.add(vid)
                    cands.append({
                        "playlist_index": idx,
                        "id": vid,
                        "duration_seconds": None,
                        "title": "",
                        "tab": "curated",
                        "expected_channel_id": ch["channel_id"],
                        "expected_channel_label": ch["label"],
                    })
            if cands:
                scan_groups.append({"label": ch["label"], "channel_id": ch["channel_id"], "candidates": cands, "curated": True})

        # Top-level expected_source_ids may span any configured channel in multi-channel mode
        rem_top = [vid for vid in top_level_expected if vid and vid not in seen_ids]
        if rem_top:
            log("discover", f"Curated mode (shared pool): inspecting {len(rem_top)} configured source IDs across {len(allowed_channel_ids)} channel(s)...")
            cands = []
            for idx, vid in enumerate(rem_top, start=1):
                seen_ids.add(vid)
                cands.append({
                    "playlist_index": idx,
                    "id": vid,
                    "duration_seconds": None,
                    "title": "",
                    "tab": "curated",
                    "expected_channel_id": "" if is_multi else resolved_channels[0]["channel_id"],
                    "expected_channel_label": "" if is_multi else resolved_channels[0]["label"],
                })
            scan_groups.append({"label": "shared-curated", "channel_id": "", "candidates": cands, "curated": True})
    else:
        for ch in resolved_channels:
            ch_cands: List[Dict[str, Any]] = []
            for tab in ch.get("include_tabs", ["videos"]):
                log("discover", f"Listing '{ch['label']}' /{tab} tab (up to {max_scan} items)...")
                tab_items = flat_list_tab(ch["source_url"], tab, max_items=max_scan)
                for item in tab_items:
                    vid = item["id"]
                    if vid in seen_ids:
                        log("discover", f"  Skipping duplicate candidate {vid} already queued from an earlier tab/channel.")
                        continue
                    seen_ids.add(vid)
                    ch_cands.append({
                        **item,
                        "expected_channel_id": ch["channel_id"],
                        "expected_channel_label": ch["label"],
                    })
            log("discover", f"  Queued {len(ch_cands)} unique candidate(s) for '{ch['label']}' across {ch.get('include_tabs')}")
            scan_groups.append({"label": ch["label"], "channel_id": ch["channel_id"], "candidates": ch_cands, "curated": False})

    # Inspect metadata with per-channel boundary_buffer stopping so one channel's
    # older uploads never halt discovery on another channel.
    all_candidates: List[Dict[str, Any]] = []
    meta_map: Dict[str, Dict[str, Any]] = {}
    for grp in scan_groups:
        grp_cands = grp["candidates"]
        all_candidates.extend(grp_cands)
        consecutive_old = 0
        for start in range(0, len(grp_cands), chunk_size):
            batch = grp_cands[start : start + chunk_size]
            ids = [b["id"] for b in batch]
            log("discover", f"Inspecting metadata [{grp['label']}] [{start + 1}..{start + len(ids)} / {len(grp_cands)}]")
            batch_meta = inspect_video_metadata(ids)
            meta_map.update(batch_meta)

            if since_dt is not None and not grp["curated"]:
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
                    log("discover", f"  Reached {consecutive_old} consecutive pre-window items on '{grp['label']}'; stopping this channel scan.")
                    break

    existing_by_id: Dict[str, Dict[str, Any]] = {}
    if catalog_path.exists():
        old_cat = read_json(catalog_path)
        for row in old_cat.get("sources", []):
            existing_by_id[row["id"]] = row

    included: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    unresolved: List[Dict[str, Any]] = []
    included_by_ch: Dict[str, int] = {ch["channel_id"]: 0 for ch in resolved_channels}
    excluded_by_ch: Dict[str, int] = {ch["channel_id"]: 0 for ch in resolved_channels}

    for cand in all_candidates:
        vid = cand["id"]
        if vid not in meta_map:
            continue
        meta = meta_map[vid]
        actual_ch_id = meta.get("channel_id") or ""
        exp_ch_id = cand.get("expected_channel_id") or ""

        owner_ok = (actual_ch_id == exp_ch_id) if exp_ch_id else (actual_ch_id in allowed_channel_ids)
        if not owner_ok:
            expected_desc = exp_ch_id if exp_ch_id else f"one of {sorted(allowed_channel_ids)}"
            excluded.append({
                "id": vid,
                "title": meta["title"],
                "date": meta.get("upload_date"),
                "channel_id": actual_ch_id,
                "channel_label": channel_label_by_id.get(actual_ch_id) or cand.get("expected_channel_label") or "",
                "expected_channel_id": exp_ch_id or None,
                "reason": f"channel_mismatch ({actual_ch_id} != {expected_desc})",
            })
            if exp_ch_id in excluded_by_ch:
                excluded_by_ch[exp_ch_id] += 1
            continue

        ch_label = channel_label_by_id.get(actual_ch_id) or cand.get("expected_channel_label") or ""
        ts_str = meta.get("upload_timestamp_utc")
        if not ts_str:
            unresolved.append({"id": vid, "title": meta["title"], "channel_id": actual_ch_id, "reason": "unresolved_date"})
            continue

        ch_rss = rss_by_channel.get(actual_ch_id, {})
        if vid in ch_rss:
            rss_ts = ch_rss[vid]["published_utc"]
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
                "channel_id": actual_ch_id,
                "channel_label": ch_label,
                "expected_channel_id": exp_ch_id or actual_ch_id,
                "reason": "outside_frozen_window",
            })
            if actual_ch_id in excluded_by_ch:
                excluded_by_ch[actual_ch_id] += 1
            continue

        prev = existing_by_id.get(vid, {})
        row: Dict[str, Any] = {
            "id": vid,
            "kind": "video",
            "channel_id": actual_ch_id,
            "channel_label": ch_label,
            "series": infer_series(
                meta["title"],
                meta.get("upload_date") or "",
                series_rules=cfg.get("series_rules"),
                channel_label=ch_label if is_multi else "",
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
        included_by_ch[actual_ch_id] = included_by_ch.get(actual_ch_id, 0) + 1

    if unresolved:
        report_path = paths["reports"] / "unresolved_discovery.json"
        write_json_atomic(report_path, unresolved)
        raise SystemExit(
            f"[error] {len(unresolved)} candidates had unresolved dates. See {report_path} before continuing."
        )

    expected_union: List[str] = []
    seen_exp: Set[str] = set()
    for ch in resolved_channels:
        for eid in ch.get("expected_source_ids") or []:
            if eid not in seen_exp:
                seen_exp.add(eid)
                expected_union.append(eid)
    for eid in top_level_expected:
        if eid not in seen_exp:
            seen_exp.add(eid)
            expected_union.append(eid)

    actual_ids = [r["id"] for r in included]
    missing_expected = [i for i in expected_union if i not in set(actual_ids)]
    unexpected_new = [i for i in actual_ids if expected_union and i not in set(expected_union)]
    if expected_union:
        log(
            "discover",
            f"Expected ID reconciliation: expected={len(expected_union)} actual={len(actual_ids)} missing={missing_expected} extra={unexpected_new}",
        )

    tsv_lines = [
        f"{r['id']}\t{r['channel_label']}\t{r['date']}\t{r['duration_seconds']}\t{r['title']}\t{r['url']}"
        if is_multi
        else f"{r['id']}\t{r['date']}\t{r['duration_seconds']}\t{r['title']}\t{r['url']}"
        for r in included
    ]
    write_text_atomic(ws / "corpus" / "raw-url-lists" / "youtube-videos.tsv", "\n".join(tsv_lines) + ("\n" if tsv_lines else ""))

    channel_summaries = [
        {
            "channel_id": ch["channel_id"],
            "label": ch["label"],
            "source_url": ch["source_url"],
            "channel_handle": ch.get("channel_handle", ""),
            "include_tabs": ch.get("include_tabs", ["videos"]),
            "included_count": included_by_ch.get(ch["channel_id"], 0),
            "excluded_count": excluded_by_ch.get(ch["channel_id"], 0),
        }
        for ch in resolved_channels
    ]

    catalog: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "slug": slug,
        "channels": channel_summaries,
        "frozen_at_utc": utc_now_iso(),
        "window": window,
        "sources": included,
        "excluded": excluded,
        "expected_reconciliation": {
            "expected_count": len(expected_union),
            "actual_count": len(included),
            "missing_expected": missing_expected,
            "unexpected_new": unexpected_new,
        },
    }
    if not is_multi:
        catalog["channel_id"] = resolved_channels[0]["channel_id"]
    write_json_atomic(catalog_path, catalog)

    rec_lines = [
        "# Source Reconciliation",
        "",
    ]
    if is_multi:
        rec_lines.extend([
            f"- **Configured channels:** {len(channel_summaries)}",
            f"- **Frozen window:** `[{window.get('since_utc')}, {window.get('until_utc')})` (`as_of_utc`: `{window.get('as_of_utc')}`)",
            f"- **Included sources (total):** {len(included)}",
            f"- **Excluded boundary/non-matching items scanned:** {len(excluded)}",
            "",
            "## Channel Roster",
            "",
            "| Channel | Canonical ID | URL | Tabs | Included | Excluded |",
            "|---|---|---|---|---:|---:|",
        ])
        for cs in channel_summaries:
            tabs_s = ", ".join(cs["include_tabs"])
            rec_lines.append(
                f"| {cs['label'].replace('|', '/')} | `{cs['channel_id']}` | `{cs['source_url']}` | `{tabs_s}` | {cs['included_count']} | {cs['excluded_count']} |"
            )
        rec_lines.append("")
    else:
        only = channel_summaries[0]
        rec_lines.extend([
            f"- **Channel URL:** `{only['source_url']}` (canonical `channel_id`: `{only['channel_id']}`)",
            f"- **Included tabs:** `{', '.join(only['include_tabs'])}` (Shorts and Live excluded unless listed)",
            f"- **Frozen window:** `[{window.get('since_utc')}, {window.get('until_utc')})` (`as_of_utc`: `{window.get('as_of_utc')}`)",
            f"- **Included sources:** {len(included)}",
            f"- **Excluded boundary/non-matching items scanned:** {len(excluded)}",
            "",
        ])

    if expected_union:
        rec_lines.extend([
            "## Expected Inventory Check",
            f"- Expected set size: {len(expected_union)}",
            f"- Actual in-window set size: {len(actual_ids)}",
            f"- Missing from actual: `{missing_expected}`",
            f"- Unexpected additions: `{unexpected_new}`",
            "",
        ])
    rec_lines.extend([
        "## Excluded Items (Not Ingested)",
        "",
        "| ID | Channel | Date | Reason | Title |",
        "|---|---|---|---|---|",
    ])
    for ex in excluded:
        ch_disp = (ex.get("channel_label") or ex.get("channel_id") or "NA").replace("|", "/")
        rec_lines.append(f"| `{ex['id']}` | {ch_disp} | `{ex.get('date') or 'NA'}` | `{ex['reason']}` | {ex.get('title', '').replace('|', '/')} |")
    rec_lines.append("")
    write_text_atomic(ws / "corpus" / "source-reconciliation.md", "\n".join(rec_lines))

    log("discover", f"Discovered {len(included)} in-window videos across {len(channel_summaries)} channel(s), excluded {len(excluded)}. Wrote catalog.json and source-reconciliation.md.")
    return catalog


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Discover YouTube channel videos within frozen window")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--max-scan", type=int, default=120)
    parser.add_argument("--boundary-buffer", type=int, default=8)
    parser.add_argument("--list-candidates", action="store_true")
    args = parser.parse_args(argv)
    if args.list_candidates:
        list_channel_candidates(args.slug, max_scan=args.max_scan)
    else:
        discover_youtube_channel(args.slug, max_scan=args.max_scan, boundary_buffer=args.boundary_buffer)


if __name__ == "__main__":
    main()
