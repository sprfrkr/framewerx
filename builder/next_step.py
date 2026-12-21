"""
Resumability inspector (`framewerx next --slug <slug>` / `python3 -m builder next`).

Reads workspace, batch plan, staging, and live manifests read-only and reports the
exact next stage, pending batch files, and copy-pasteable commands so interrupted
multi-agent builds never stall or require manual state archaeology.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import get_build_paths, read_json, resolve_publish_root


def inspect_next_step(slug: str, dest_root: Optional[Path] = None) -> Dict[str, Any]:
    """Determine the exact pending pipeline stage and actionable commands for `slug`."""
    paths = get_build_paths(slug)
    ws = paths["workspace"]
    cfg_path = paths["config"]
    resolved_root = resolve_publish_root(dest_root)
    cfg_preview = read_json(cfg_path) if cfg_path.exists() else {}
    live_dir = resolved_root / (cfg_preview.get("publish_dir_name") or slug)

    if not cfg_path.exists():
        return {
            "slug": slug,
            "stage": "init",
            "status": "not_initialized",
            "reason": f"Missing config file at {cfg_path}.",
            "pending_items": [],
            "commands": [
                f"framewerx init --slug {slug} --channel <youtube-channel-url> --days 70 --preview",
                f"framewerx init --slug {slug} --channel <youtube-channel-url> --days 70",
            ],
        }

    cfg = read_json(cfg_path)
    adapter = cfg.get("adapter", "youtube_channel")
    visual_mode = (cfg.get("visual_policy") or {}).get("mode", "none")
    prompt_ver = (cfg.get("prompt_versions") or {}).get("extract", "1.0.0")
    cat_path = ws / "corpus" / "catalog.json"

    if not cat_path.exists():
        cmd = (
            f"framewerx discover --slug {slug}"
            if adapter == "youtube_channel"
            else f"framewerx fetch --slug {slug}"
        )
        return {
            "slug": slug,
            "stage": "discover" if adapter == "youtube_channel" else "fetch",
            "status": "pending_discovery",
            "reason": "corpus/catalog.json has not been created yet.",
            "pending_items": [],
            "commands": [cmd],
        }

    catalog = read_json(cat_path)
    sources = catalog.get("sources", [])
    unfetched = [s["id"] for s in sources if s.get("fetch_status") not in ("fetched", "partial", "gap")]
    if unfetched:
        return {
            "slug": slug,
            "stage": "fetch",
            "status": "pending_fetch",
            "reason": f"{len(unfetched)} source(s) still need caption acquisition.",
            "pending_items": unfetched[:20],
            "commands": [f"framewerx fetch --slug {slug}"],
        }

    usable = [s for s in sources if s.get("fetch_status") in ("fetched", "partial")]

    # Check extraction + review completeness first so already-extracted or published
    # visual libraries never stall on disposable tmp_sheets/ montages.
    extracts_dir = ws / "insights" / "extracts"
    pending_extracts: List[Dict[str, str]] = []
    for s in usable:
        sid = s["id"]
        ep = extracts_dir / f"{sid}.json"
        if not ep.exists():
            pending_extracts.append({"id": sid, "reason": "missing_extract"})
            continue
        ext = read_json(ep)
        if ext.get("clean_sha256") != s.get("clean_sha256"):
            pending_extracts.append({"id": sid, "reason": "transcript_hash_changed"})
        elif ext.get("prompt_version") != prompt_ver:
            pending_extracts.append({"id": sid, "reason": "prompt_version_changed"})
        elif ext.get("second_pass") is not True or ext.get("review_status") != "reviewed":
            pending_extracts.append({"id": sid, "reason": f"review_status={ext.get('review_status')}"})

    # Opt-in visual pipeline gate: ensure storyboards/keyframes + contact sheets exist before pending extraction
    if pending_extracts and visual_mode != "none" and usable:
        missing_vis: List[str] = []
        missing_sheets: List[str] = []
        for item in pending_extracts:
            sid = item["id"]
            vdir = ws / "corpus" / "visuals" / sid
            if visual_mode == "storyboard_plus_keyframes":
                if not (vdir / "visual_index.json").exists():
                    missing_vis.append(sid)
                elif not (paths["base"] / "tmp_sheets" / sid / "sheets_index.json").exists():
                    missing_sheets.append(sid)
            elif not (vdir / "storyboard_index.json").exists():
                missing_vis.append(sid)

        if missing_vis:
            return {
                "slug": slug,
                "stage": "visuals",
                "status": "pending_visuals",
                "reason": f"{len(missing_vis)} source(s) missing visual artifacts for mode={visual_mode}.",
                "pending_items": missing_vis[:20],
                "commands": [
                    f"framewerx visuals --slug {slug}",
                    f"framewerx sheets --slug {slug}" if visual_mode == "storyboard_plus_keyframes" else "",
                ],
            }
        if missing_sheets:
            return {
                "slug": slug,
                "stage": "sheets",
                "status": "pending_sheets",
                "reason": f"{len(missing_sheets)} source(s) missing 3x3 contact sheets under tmp_sheets/.",
                "pending_items": missing_sheets[:20],
                "commands": [f"framewerx sheets --slug {slug}"],
            }

    if pending_extracts:
        batch_files = sorted(str(p) for p in paths["batches"].glob("batch_*.json")) if paths["batches"].exists() else []
        prompt_file = (
            "prompts/extract-pass1-pass2-visual.md"
            if visual_mode != "none"
            else "prompts/extract-pass1-pass2.md"
        )
        cmds = [
            f"framewerx prepare --slug {slug}",
            f"# Run agent two-pass extraction using {prompt_file} + prompts/review-reference.md",
            f"framewerx anchor --slug {slug}",
            f"framewerx validate --slug {slug} --scope source",
        ]
        return {
            "slug": slug,
            "stage": "extract_and_review",
            "status": "awaiting_review",
            "reason": f"{len(pending_extracts)} of {len(usable)} usable source(s) await extraction or Pass 2 review.",
            "pending_items": pending_extracts[:25],
            "batch_files": batch_files,
            "commands": cmds,
        }

    # Check source validation / synthesis / staging / verification / publish state
    staged_man = paths["staged"] / "manifest.json"
    if not staged_man.exists():
        return {
            "slug": slug,
            "stage": "validate_and_compile",
            "status": "ready_for_compile",
            "reason": "All usable extracts are reviewed; validate synthesis and compile into staging.",
            "pending_items": [],
            "commands": [
                f"framewerx validate --slug {slug} --scope library",
                f"framewerx compile --slug {slug}",
            ],
        }

    sman = read_json(staged_man)
    s_status = sman.get("release_status", "staged")
    if s_status not in ("verified_complete", "verified_partial"):
        return {
            "slug": slug,
            "stage": "verify",
            "status": "ready_to_verify",
            "reason": f"Staged build rev={sman.get('build_revision')} has status='{s_status}'.",
            "pending_items": [],
            "commands": [
                f"framewerx verify --slug {slug} --target staged",
                f"framewerx evaluate --slug {slug} --eval-file evaluations/<slug>-eval-candidates.json",
            ],
        }

    live_man = live_dir / "manifest.json"
    if not live_man.exists() or read_json(live_man).get("build_revision") != sman.get("build_revision"):
        return {
            "slug": slug,
            "stage": "publish",
            "status": "ready_to_publish",
            "reason": f"Verified staged rev={sman.get('build_revision')} ({s_status}) is ready to publish to {live_dir}.",
            "pending_items": [],
            "commands": [
                f"framewerx publish --slug {slug} --dest-root {resolved_root}",
                f"framewerx verify --slug {slug} --target live --dest-root {resolved_root}",
            ],
        }

    return {
        "slug": slug,
        "stage": "done",
        "status": "published_current",
        "reason": f"Live library at {live_dir} matches verified rev={sman.get('build_revision')} ({s_status}).",
        "pending_items": [],
        "commands": [f"framewerx status --slug {slug} --dest-root {resolved_root}"],
    }


def format_next_step_text(info: Dict[str, Any]) -> str:
    """Render a concise human-readable summary of `inspect_next_step` output."""
    lines = [
        f"[next] slug={info['slug']} stage={info['stage']} status={info['status']}",
        f"[next] {info['reason']}",
    ]
    pending = info.get("pending_items") or []
    if pending:
        lines.append(f"[next] Pending ({len(pending)} shown): {pending[:10]}")
    batches = info.get("batch_files") or []
    if batches:
        lines.append(f"[next] Batch files ({len(batches)}): {', '.join(batches[:5])}")
    cmds = [c for c in info.get("commands") or [] if c]
    if cmds:
        lines.append("[next] Recommended commands:")
        for c in cmds:
            lines.append(f"  {c}")
    return "\n".join(lines)
