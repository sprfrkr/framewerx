"""
Stage 1: Initialize or preview a framework workspace under .build/<slug>/workspace/.

    Supports preview, new build, resume, and explicit update modes without touching
    live published library directories.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import (
    get_build_paths,
    log,
    parse_utc_iso,
    read_json,
    resolve_publish_root,
    utc_now_iso,
    validate_slug,
    write_json_atomic,
)


def compute_window(
    days: Optional[int],
    as_of: Optional[str],
    since: Optional[str],
    until: Optional[str],
) -> Dict[str, Any]:
    """Resolve an immutable UTC interval [since_utc, until_utc) for discovery."""
    as_of_dt = parse_utc_iso(as_of) if as_of else parse_utc_iso(utc_now_iso())
    if since or until:
        since_dt = parse_utc_iso(since) if since else None
        until_dt = parse_utc_iso(until) if until else as_of_dt
        return {
            "mode": "explicit_dates",
            "days": days,
            "as_of_utc": as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "since_utc": since_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if since_dt else None,
            "until_utc": until_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if until_dt else None,
            "inclusive_start": True,
            "exclusive_end": False,
        }
    if days is not None:
        since_dt = as_of_dt - timedelta(days=days)
        return {
            "mode": "rolling_frozen",
            "days": days,
            "as_of_utc": as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "since_utc": since_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "until_utc": as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "inclusive_start": True,
            "exclusive_end": False,
        }
    return {
        "mode": "all",
        "days": None,
        "as_of_utc": as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "since_utc": None,
        "until_utc": None,
        "inclusive_start": True,
        "exclusive_end": False,
    }


def _normalize_channels(
    source_url: str = "",
    channel_handle: str = "",
    channel_id: str = "",
    include_tabs: Optional[List[str]] = None,
    channels: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Normalize single-channel flags or multi-channel entries into deduplicated channel specs."""
    default_tabs = include_tabs or ["videos"]
    out: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()

    raw_items: List[Dict[str, Any]] = []
    if channels:
        raw_items.extend(channels)
    elif source_url:
        raw_items.append({
            "source_url": source_url,
            "channel_handle": channel_handle,
            "channel_id": channel_id,
            "include_tabs": default_tabs,
        })

    for item in raw_items:
        url = str(item.get("source_url", "")).strip().rstrip("/")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        entry: Dict[str, Any] = {
            "source_url": url,
            "include_tabs": list(item.get("include_tabs") or default_tabs),
        }
        if item.get("label"):
            entry["label"] = str(item["label"]).strip()
        if item.get("channel_handle"):
            entry["channel_handle"] = str(item["channel_handle"]).strip()
        if item.get("channel_id"):
            entry["channel_id"] = str(item["channel_id"]).strip()
        if item.get("expected_source_ids"):
            entry["expected_source_ids"] = [str(x).strip() for x in item["expected_source_ids"] if str(x).strip()]
        out.append(entry)
    return out


def _channel_config_signature(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return a canonical list of configured channels for change detection on re-init."""
    if cfg.get("channels"):
        return _normalize_channels(channels=cfg["channels"], include_tabs=cfg.get("include_tabs"))
    return _normalize_channels(
        source_url=cfg.get("source_url", ""),
        channel_handle=cfg.get("channel_handle", ""),
        channel_id=cfg.get("channel_id", ""),
        include_tabs=cfg.get("include_tabs"),
    )


def load_channels_file(path: Path) -> List[Dict[str, Any]]:
    """Parse a JSON array (objects or URL strings) or newline-delimited URL list into channel specs."""
    import json

    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        raw = json.loads(text)
        out: List[Dict[str, Any]] = []
        for entry in raw:
            if isinstance(entry, str):
                out.append({"source_url": entry.strip()})
            elif isinstance(entry, dict) and entry.get("source_url"):
                out.append(entry)
        return out
    return [{"source_url": line.strip()} for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def init_workspace(
    slug: str,
    title: str,
    domain_description: str,
    adapter: str,
    source_url: str = "",
    channel_handle: str = "",
    channel_id: str = "",
    days: Optional[int] = None,
    as_of: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    include_tabs: Optional[List[str]] = None,
    expected_source_ids: Optional[List[str]] = None,
    channels: Optional[List[Dict[str, Any]]] = None,
    publish_dir_name: Optional[str] = None,
    visual_mode: str = "none",
    max_temp_height: int = 480,
    max_keyframes_per_video: int = 48,
    facet_keys: Optional[List[str]] = None,
    ocr_enabled: bool = True,
    preview: bool = False,
    resume: bool = False,
    update: bool = False,
    dest_root: Optional[Path] = None,
    series_rules: Optional[List[Dict[str, str]]] = None,
    visual_cue_terms: Optional[List[str]] = None,
    weak_query_tokens: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Preview, initialize, resume, or explicitly update a framework build workspace."""
    validate_slug(slug)
    if publish_dir_name:
        validate_slug(publish_dir_name)
    paths = get_build_paths(slug)
    resolved_dest_root = resolve_publish_root(dest_root)
    live_dir_name = publish_dir_name or slug
    live_dest = resolved_dest_root / live_dir_name
    tabs = include_tabs or ["videos"]

    norm_channels = _normalize_channels(
        source_url=source_url,
        channel_handle=channel_handle,
        channel_id=channel_id,
        include_tabs=tabs,
        channels=channels,
    )
    if not norm_channels:
        raise SystemExit("[error] At least one --channel URL or --channels-file entry is required.")
    is_multi = len(norm_channels) > 1

    # Refuse to collide with an unrelated non-framework live folder
    if live_dest.exists() and not (live_dest / "manifest.json").exists() and not (live_dest / "00-START-HERE.md").exists():
        if any(live_dest.iterdir()):
            raise SystemExit(
                f"[error] Destination {live_dest} exists and does not look like a framework directory. Refusing to continue."
            )

    window = compute_window(days=days, as_of=as_of, since=since, until=until)
    if is_multi:
        ch_desc = ", ".join(c.get("label") or c["source_url"] for c in norm_channels)
        default_desc = f"Decision-oriented reference library built from multiple sources: {ch_desc}."
    else:
        default_desc = f"Decision-oriented reference library built from {norm_channels[0]['source_url']}."

    config: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "slug": slug,
        "title": title or slug.upper(),
        "domain_description": domain_description or default_desc,
        "adapter": adapter,
        "include_tabs": tabs,
        "window": window,
        "caption_policy": {
            "languages": ["en"],
            "prefer_manual": True,
            "allow_auto_captions": True,
            "allow_auto_translations": False,
        },
        "visual_policy": {
            "mode": visual_mode,
            "storyboard_format": "sb0",
            "max_temp_height": max_temp_height,
            "keyframe_max_width": 1280,
            "jpeg_quality": 4,
            "max_keyframes_per_video": max_keyframes_per_video,
            "min_frame_spacing_sec": 5.0,
            "scene_threshold": 0.28,
            "ocr_enabled": ocr_enabled,
            "keep_temp_video": False,
            "cue_terms": visual_cue_terms or [],
        },
        "allowed_kinds": [
            "insight",
            "tactic",
            "diagnostic",
            "anti-pattern",
            "definition",
            "metric",
            "framework",
        ],
        "allowed_statuses": ["active", "retired", "superseded"],
        # Keep default facet_keys domain-neutral; supply domain facets via --facets or framework.json.
        "facet_keys": facet_keys if facet_keys is not None else [],
        "series_rules": series_rules or [],
        "weak_query_tokens": weak_query_tokens or [],
        "prompt_versions": {
            "extract": "1.0.0",
            "taxonomy": "1.0.0",
            "reconciliation": "1.0.0",
            "review": "1.0.0",
        },
        "expected_source_ids": expected_source_ids or [],
    }
    if publish_dir_name:
        config["publish_dir_name"] = publish_dir_name
    # Preserve legacy single-channel fields when only one channel is configured;
    # store the channels array cleanly for multi-channel builds so channel 0 is never treated as sole source.
    if is_multi:
        config["channels"] = norm_channels
    else:
        only = norm_channels[0]
        config["source_url"] = only["source_url"]
        config["channel_handle"] = only.get("channel_handle", channel_handle)
        config["channel_id"] = only.get("channel_id", channel_id)
        if only.get("expected_source_ids") and not config["expected_source_ids"]:
            config["expected_source_ids"] = only["expected_source_ids"]

    existing_cfg = paths["config"].exists()
    operation = "preview" if preview else ("resume" if resume else ("update" if update else "new"))

    log("init", f"Operation={operation} slug={slug} adapter={adapter} channels={len(norm_channels)}")
    if is_multi:
        for idx, ch in enumerate(norm_channels, start=1):
            log("init", f"  channel[{idx}]: {ch.get('label') or ch['source_url']} ({ch['source_url']})")
    log("init", f"Frozen window: mode={window['mode']} since={window['since_utc']} until={window['until_utc']} as_of={window['as_of_utc']}")
    log("init", f"Work directory: {paths['workspace']}")
    log("init", f"Target publish path: {live_dest} (live exists={live_dest.exists()})")

    if preview:
        log("init", "Preview mode: zero directories or files written.")
        return {"operation": "preview", "config": config, "existing_config": existing_cfg}

    if existing_cfg and not (resume or update):
        old_cfg = read_json(paths["config"])
        if old_cfg.get("window") != config.get("window") or _channel_config_signature(old_cfg) != _channel_config_signature(config):
            raise SystemExit(
                f"[error] Build workspace {paths['base']} already exists with different config. Pass --resume or --update."
            )
        log("init", "Identical build config already initialized; continuing cleanly.")

    if update and existing_cfg:
        old_cfg = read_json(paths["config"])
        log("init", f"Updating window from {old_cfg.get('window')} -> {config['window']}")

    ws = paths["workspace"]
    for rel in [
        "corpus/raw-url-lists",
        "corpus/transcripts/raw",
        "corpus/visuals",
        "insights/extracts",
        "taxonomy",
        "analysis/playbooks",
        "analysis/fixtures",
        "cursor-rule",
        ".cursor/rules",
        "scripts",
    ]:
        (ws / rel).mkdir(parents=True, exist_ok=True)
    for key in ["staged", "backups", "batches", "reports"]:
        paths[key].mkdir(parents=True, exist_ok=True)

    # Preserve existing config fields on resume
    if resume and existing_cfg:
        log("init", "Resume mode: keeping existing frozen framework.json.")
        return {"operation": "resume", "config": read_json(paths["config"]), "paths": {k: str(v) for k, v in paths.items()}}

    write_json_atomic(paths["config"], config)
    log("init", f"Wrote config: {paths['config']}")
    return {"operation": operation, "config": config, "paths": {k: str(v) for k, v in paths.items()}}


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Initialize or preview a framework workspace")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--title", default="")
    parser.add_argument("--description", default="")
    parser.add_argument("--adapter", default="youtube_channel", choices=["youtube_channel", "local_transcripts"])
    parser.add_argument("--channel", action="append", default=[], help="Source channel URL (repeatable for multi-channel builds)")
    parser.add_argument("--channels-file", default=None, help="JSON array or newline-delimited file of channel configs/URLs")
    parser.add_argument("--publish-dir-name", default=None, help="Optional live folder name decoupled from immutable internal slug")
    parser.add_argument("--handle", default="")
    parser.add_argument("--channel-id", default="")
    parser.add_argument("--days", type=int, default=None)
    parser.add_argument("--as-of", default=None, help="Frozen UTC timestamp, e.g. 2026-12-18T14:56:00Z")
    parser.add_argument("--since", default=None)
    parser.add_argument("--until", default=None)
    parser.add_argument("--tabs", default="videos", help="Comma-separated tabs (default: videos)")
    parser.add_argument("--expected-ids-file", default=None, help="Optional JSON/TXT file listing expected source IDs")
    parser.add_argument("--visual-mode", default="none", choices=["none", "storyboard_only", "storyboard_plus_keyframes"])
    parser.add_argument("--max-temp-height", type=int, default=480)
    parser.add_argument("--max-keyframes", type=int, default=48)
    parser.add_argument("--visual-cues", default="", help="Comma-separated extra domain visual cue terms")
    parser.add_argument("--facets", default="", help="Comma-separated applicability facet keys")
    parser.add_argument("--weak-tokens", default="", help="Comma-separated domain noise tokens for query matching")
    parser.add_argument("--dest-root", default=None, help="Target library publish root")
    parser.add_argument("--no-ocr", action="store_true")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args(argv)

    channel_entries: List[Dict[str, Any]] = []
    if args.channels_file:
        channel_entries.extend(load_channels_file(Path(args.channels_file)))
    for url in args.channel:
        channel_entries.append({"source_url": url})

    expected_ids: List[str] = []
    if args.expected_ids_file:
        p = Path(args.expected_ids_file)
        text = p.read_text(encoding="utf-8").strip()
        if text.startswith("["):
            import json
            expected_ids = json.loads(text)
        else:
            expected_ids = [line.strip() for line in text.splitlines() if line.strip()]

    facet_list = [f.strip() for f in args.facets.split(",") if f.strip()] or None
    init_workspace(
        slug=args.slug,
        title=args.title or args.slug.upper(),
        domain_description=args.description,
        adapter=args.adapter,
        source_url=channel_entries[0]["source_url"] if len(channel_entries) == 1 else "",
        channel_handle=args.handle,
        channel_id=args.channel_id,
        channels=channel_entries if len(channel_entries) > 1 else (channel_entries if args.channels_file else None),
        publish_dir_name=args.publish_dir_name,
        days=args.days,
        as_of=args.as_of,
        since=args.since,
        until=args.until,
        include_tabs=[t.strip() for t in args.tabs.split(",") if t.strip()],
        expected_source_ids=expected_ids,
        visual_mode=args.visual_mode,
        max_temp_height=args.max_temp_height,
        max_keyframes_per_video=args.max_keyframes,
        visual_cue_terms=[t.strip() for t in args.visual_cues.split(",") if t.strip()] or None,
        facet_keys=facet_list,
        weak_query_tokens=[t.strip().lower() for t in args.weak_tokens.split(",") if t.strip()] or None,
        ocr_enabled=not args.no_ocr,
        preview=args.preview,
        resume=args.resume,
        update=args.update,
        dest_root=Path(args.dest_root) if args.dest_root else None,
    )


if __name__ == "__main__":
    main()
