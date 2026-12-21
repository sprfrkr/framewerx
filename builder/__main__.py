"""
Unified CLI entry point for framewerx (`framewerx <command>` or `python3 -m builder <command>`).

Dispatches deterministic pipeline stages while enforcing clean CLI boundaries:
two-pass extraction and cross-source synthesis require agent review and stop cleanly
with `awaiting_review` when pending work remains.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List, Optional

from .anchor_extract import anchor_single_extract
from .common import check_preflight, get_build_paths, read_json, resolve_publish_root
from .compile_library import compile_to_staged
from .contact_sheets import generate_all_sheets
from .discover_youtube import discover_youtube_channel, list_channel_candidates
from .evaluate_reference import evaluate_library
from .extract_visuals import extract_all_visuals
from .fetch_transcripts import fetch_all_transcripts
from .init_framework import init_workspace, load_channels_file
from .next_step import format_next_step_text, inspect_next_step
from .prepare_extraction_batches import prepare_batches
from .publish_framework import publish_staged, rollback_live
from .scaffold_framework_docs import scaffold_docs
from .validate_extracts import validate_workspace
from .verify_framework import verify_library_dir


def cmd_status(slug: str, dest_root: Optional[Path] = None) -> None:
    """Report current build, extraction, staging, and live publication state without mutating files."""
    paths = get_build_paths(slug)
    ws = paths["workspace"]
    resolved_root = resolve_publish_root(dest_root)
    cfg = read_json(paths["config"]) if paths["config"].exists() else {}
    live = resolved_root / (cfg.get("publish_dir_name") or slug)
    cat_path = ws / "corpus" / "catalog.json"
    staged_man = paths["staged"] / "manifest.json"
    live_man = live / "manifest.json"

    summary = {
        "slug": slug,
        "initialized": paths["config"].exists(),
        "discovered": cat_path.exists(),
        "sources_total": 0,
        "fetched": 0,
        "partial": 0,
        "gap": 0,
        "extracts_present": len(list((ws / "insights" / "extracts").glob("*.json"))) if (ws / "insights" / "extracts").exists() else 0,
        "extracts_reviewed": 0,
        "staged_revision": read_json(staged_man)["build_revision"] if staged_man.exists() else None,
        "staged_status": read_json(staged_man)["release_status"] if staged_man.exists() else None,
        "publish_root": str(resolved_root),
        "live_revision": read_json(live_man)["build_revision"] if live_man.exists() else None,
        "live_status": read_json(live_man)["release_status"] if live_man.exists() else None,
    }
    if cat_path.exists():
        cat = read_json(cat_path)
        srcs = cat.get("sources", [])
        summary["sources_total"] = len(srcs)
        summary["fetched"] = sum(1 for s in srcs if s.get("fetch_status") == "fetched")
        summary["partial"] = sum(1 for s in srcs if s.get("fetch_status") == "partial")
        summary["gap"] = sum(1 for s in srcs if s.get("fetch_status") == "gap")
    if (ws / "insights" / "extracts").exists():
        for p in (ws / "insights" / "extracts").glob("*.json"):
            if read_json(p).get("review_status") == "reviewed":
                summary["extracts_reviewed"] += 1
    print(json.dumps(summary, indent=2))


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="framewerx",
        description="Zero-dependency YouTube-to-decision-library compiler",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight", help="Check Python SQLite FTS5, yt-dlp, optional visual tools, and publish permissions")
    p_pre.add_argument("--visual", action="store_true", help="Require ffmpeg and ffprobe for visual extraction")
    p_pre.add_argument("--no-yt-dlp", action="store_true", help="Skip yt-dlp requirement (for offline/synthetic builds)")
    p_pre.add_argument("--dest-root", default=None, help="Target library publish root (env: FRAMEWERX_LIBRARY_ROOT, default: ./libraries)")

    p_st = sub.add_parser("status", help="Inspect build & publication status")
    p_st.add_argument("--slug", required=True)
    p_st.add_argument("--dest-root", default=None)

    p_next = sub.add_parser("next", help="Report exact next pending stage, batch files, and commands for resuming a build")
    p_next.add_argument("--slug", required=True)
    p_next.add_argument("--dest-root", default=None)
    p_next.add_argument("--json", action="store_true")

    p_init = sub.add_parser("init", help="Preview, initialize, resume, or update a framework build")
    p_init.add_argument("--slug", required=True)
    p_init.add_argument("--title", default="")
    p_init.add_argument("--description", default="")
    p_init.add_argument("--adapter", default="youtube_channel", choices=["youtube_channel", "local_transcripts"])
    p_init.add_argument("--channel", action="append", default=[], help="Source channel URL (repeatable for multi-channel builds)")
    p_init.add_argument("--channels-file", default=None, help="JSON array or newline-delimited file of channel configs/URLs")
    p_init.add_argument("--publish-dir-name", default=None, help="Optional live folder name decoupled from immutable internal slug")
    p_init.add_argument("--handle", default="")
    p_init.add_argument("--channel-id", default="")
    p_init.add_argument("--days", type=int, default=None)
    p_init.add_argument("--as-of", default=None)
    p_init.add_argument("--since", default=None)
    p_init.add_argument("--until", default=None)
    p_init.add_argument("--tabs", default="videos")
    p_init.add_argument("--expected-ids-file", default=None)
    p_init.add_argument("--visual-mode", default="none", choices=["none", "storyboard_only", "storyboard_plus_keyframes"])
    p_init.add_argument("--max-temp-height", type=int, default=480)
    p_init.add_argument("--max-keyframes", type=int, default=48)
    p_init.add_argument("--visual-cues", default="", help="Comma-separated extra domain visual cue terms")
    p_init.add_argument("--facets", default="", help="Comma-separated applicability facet keys")
    p_init.add_argument("--weak-tokens", default="", help="Comma-separated domain noise tokens for query matching")
    p_init.add_argument("--no-ocr", action="store_true")
    p_init.add_argument("--dest-root", default=None)
    p_init.add_argument("--preview", action="store_true")
    p_init.add_argument("--resume", action="store_true")
    p_init.add_argument("--update", action="store_true")

    p_disc = sub.add_parser("discover", help="Discover YouTube channel videos and freeze catalog.json")
    p_disc.add_argument("--slug", required=True)
    p_disc.add_argument("--max-scan", type=int, default=120)
    p_disc.add_argument("--boundary-buffer", type=int, default=8)
    p_disc.add_argument("--list-candidates", action="store_true", help="Scan tabs non-destructively into reports/candidates.json for video curation")

    p_fetch = sub.add_parser("fetch", help="Download and clean English captions + cue offset maps")
    p_fetch.add_argument("--slug", required=True)
    p_fetch.add_argument("--force", action="store_true")
    p_fetch.add_argument("--ids", default="")

    p_vis = sub.add_parser("visuals", help="Extract storyboards and targeted keyframes for visual frameworks")
    p_vis.add_argument("--slug", required=True)
    p_vis.add_argument("--force", action="store_true")
    p_vis.add_argument("--ids", default="")

    p_sheets = sub.add_parser("sheets", help="Build temporary 3x3 JPEG contact sheets under .build/<slug>/tmp_sheets/")
    p_sheets.add_argument("--slug", required=True)
    p_sheets.add_argument("--ids", default="")
    p_sheets.add_argument("--cols", type=int, default=3)
    p_sheets.add_argument("--rows", type=int, default=3)
    p_sheets.add_argument("--tile-w", type=int, default=480)
    p_sheets.add_argument("--tile-h", type=int, default=270)
    p_sheets.add_argument("--quality", type=int, default=5)
    p_sheets.add_argument("--force", action="store_true")

    p_prep = sub.add_parser("prepare", help="Prepare balanced extraction batches")
    p_prep.add_argument("--slug", required=True)
    p_prep.add_argument("--workers", type=int, default=6)
    p_prep.add_argument("--calibrate-ids", default="")

    p_anc = sub.add_parser("anchor", help="Anchor verbatim extract quotes to exact cue & char offsets")
    p_anc.add_argument("--slug", required=True)
    p_anc.add_argument("--source-id", default=None)

    p_val = sub.add_parser("validate", help="Validate per-source extracts or full library synthesis")
    p_val.add_argument("--slug", required=True)
    p_val.add_argument("--scope", default="source", choices=["source", "library"])

    p_comp = sub.add_parser("compile", help="Compile staged JSONL, SQLite FTS5, taxonomy, and routers")
    p_comp.add_argument("--slug", required=True)
    p_comp.add_argument("--dest-root", default=None)

    p_scaf = sub.add_parser("scaffold", help="Render consumer docs & agent adapters in staging")
    p_scaf.add_argument("--slug", required=True)
    p_scaf.add_argument("--dest-root", default=None)
    p_scaf.add_argument("--force-all", action="store_true")

    p_ver = sub.add_parser("verify", help="Verify compiled library integrity and portability")
    p_ver.add_argument("--slug", required=True)
    p_ver.add_argument("--target", default="staged", choices=["staged", "live"])
    p_ver.add_argument("--dest-root", default=None)

    p_eval = sub.add_parser("evaluate", help="Run retrieval & negative-control evaluation")
    p_eval.add_argument("--slug", required=True)
    p_eval.add_argument("--eval-file", required=True)
    p_eval.add_argument("--blind-file", default=None)
    p_eval.add_argument("--target", default="staged", choices=["staged", "live"])
    p_eval.add_argument("--dest-root", default=None)

    p_pub = sub.add_parser("publish", help="Atomically publish verified staged build to publish root/<slug>")
    p_pub.add_argument("--slug", required=True)
    p_pub.add_argument("--dest-root", default=None)

    p_rb = sub.add_parser("rollback", help="Restore prior live release from backup")
    p_rb.add_argument("--slug", required=True)
    p_rb.add_argument("--dest-root", default=None)

    args = parser.parse_args(argv)
    dest_opt = Path(args.dest_root) if getattr(args, "dest_root", None) else None

    if args.cmd == "preflight":
        check_preflight(
            require_yt_dlp=not args.no_yt_dlp,
            require_visual_tools=args.visual,
            dest_root=dest_opt,
        )
    elif args.cmd == "status":
        cmd_status(args.slug, dest_root=dest_opt)
    elif args.cmd == "next":
        info = inspect_next_step(args.slug, dest_root=dest_opt)
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            print(format_next_step_text(info))
    elif args.cmd == "init":
        channel_entries = []
        if args.channels_file:
            channel_entries.extend(load_channels_file(Path(args.channels_file)))
        for url in args.channel:
            channel_entries.append({"source_url": url})
        expected_ids: List[str] = []
        if args.expected_ids_file:
            txt = Path(args.expected_ids_file).read_text(encoding="utf-8").strip()
            expected_ids = json.loads(txt) if txt.startswith("[") else [l.strip() for l in txt.splitlines() if l.strip()]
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
            facet_keys=[f.strip() for f in args.facets.split(",") if f.strip()] or None,
            weak_query_tokens=[t.strip().lower() for t in args.weak_tokens.split(",") if t.strip()] or None,
            ocr_enabled=not args.no_ocr,
            preview=args.preview,
            resume=args.resume,
            update=args.update,
            dest_root=dest_opt,
        )
    elif args.cmd == "discover":
        if args.list_candidates:
            list_channel_candidates(args.slug, max_scan=args.max_scan)
        else:
            discover_youtube_channel(args.slug, max_scan=args.max_scan, boundary_buffer=args.boundary_buffer)
    elif args.cmd == "fetch":
        ids = [s.strip() for s in args.ids.split(",") if s.strip()] or None
        fetch_all_transcripts(args.slug, force=args.force, only_ids=ids)
    elif args.cmd == "visuals":
        ids = [s.strip() for s in args.ids.split(",") if s.strip()] or None
        extract_all_visuals(args.slug, only_ids=ids, force=args.force)
    elif args.cmd == "sheets":
        ids = [s.strip() for s in args.ids.split(",") if s.strip()] or None
        generate_all_sheets(
            slug=args.slug,
            only_ids=ids,
            cols=args.cols,
            rows=args.rows,
            tile_w=args.tile_w,
            tile_h=args.tile_h,
            quality=args.quality,
            force=args.force,
        )
    elif args.cmd == "prepare":
        cal = [s.strip() for s in args.calibrate_ids.split(",") if s.strip()] or None
        prepare_batches(args.slug, workers=args.workers, calibrate_ids=cal)
    elif args.cmd == "anchor":
        paths = get_build_paths(args.slug)
        if args.source_id:
            anchor_single_extract(args.slug, args.source_id)
        else:
            for ext_p in sorted((paths["workspace"] / "insights" / "extracts").glob("*.json")):
                anchor_single_extract(args.slug, ext_p.stem)
    elif args.cmd == "validate":
        validate_workspace(args.slug, scope=args.scope)
    elif args.cmd == "compile":
        compile_to_staged(args.slug)
        scaffold_docs(args.slug, dest_root=dest_opt)
    elif args.cmd == "scaffold":
        scaffold_docs(args.slug, dest_root=dest_opt, force_all=args.force_all)
    elif args.cmd == "verify":
        paths = get_build_paths(args.slug)
        cfg = read_json(paths["config"]) if paths["config"].exists() else {}
        live_name = cfg.get("publish_dir_name") or args.slug
        target = paths["staged"] if args.target == "staged" else (resolve_publish_root(dest_opt) / live_name)
        verify_library_dir(target, update_manifest_status=(args.target == "staged"), dest_root=dest_opt)
    elif args.cmd == "evaluate":
        paths = get_build_paths(args.slug)
        cfg = read_json(paths["config"]) if paths["config"].exists() else {}
        live_name = cfg.get("publish_dir_name") or args.slug
        target = paths["staged"] if args.target == "staged" else (resolve_publish_root(dest_opt) / live_name)
        evaluate_library(
            args.slug,
            eval_file=Path(args.eval_file),
            target_dir=target,
            blind_file=Path(args.blind_file) if args.blind_file else None,
        )
    elif args.cmd == "publish":
        publish_staged(args.slug, dest_root=dest_opt)
    elif args.cmd == "rollback":
        rollback_live(args.slug, dest_root=dest_opt)


if __name__ == "__main__":
    main()
