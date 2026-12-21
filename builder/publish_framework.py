"""
Stage 10: Atomic staged-to-live publication and rollback with lock protection
and post-publish smoke checks.
"""

from __future__ import annotations

import argparse
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from .common import (
    copytree_ignore_icloud,
    get_build_paths,
    log,
    publish_lock,
    purge_icloud_conflicts,
    read_json,
    resolve_publish_root,
    safe_rmtree,
    write_json_atomic,
)
from .verify_framework import verify_library_dir


def publish_staged(slug: str, dest_root: Optional[Path] = None) -> Path:
    """
    Purge any iCloud conflict placeholders, verify staged build, acquire exclusive lock,
    back up previous live release if present, promote staged -> live atomically, and
    run post-publish smoke checks.
    """
    resolved_root = resolve_publish_root(dest_root)
    paths = get_build_paths(slug)
    staged = paths["staged"]
    if not staged.exists():
        raise SystemExit(f"[publish] Missing staged build at {staged}. Run compile first.")

    # Remove any iCloud conflict copies / Finder metadata injected in staged before verifying
    purge_icloud_conflicts(staged)

    # Support optional publish_dir_name decoupled from immutable internal slug
    cfg = read_json(paths["config"]) if paths["config"].exists() else {}
    dir_name = cfg.get("publish_dir_name") or slug

    # Verify staged release right before touching live destination
    v_res = verify_library_dir(staged, update_manifest_status=True, dest_root=resolved_root)
    manifest = read_json(staged / "manifest.json")
    log("publish", f"Staged build verified ({v_res['release_status']}); promoting to {resolved_root / dir_name}...")

    resolved_root.mkdir(parents=True, exist_ok=True)
    live_dir = resolved_root / dir_name
    tmp_dest = resolved_root / f".{dir_name}.publishing"

    with publish_lock(paths["lock"], timeout_sec=5.0):
        if tmp_dest.exists():
            safe_rmtree(tmp_dest)
        shutil.copytree(staged, tmp_dest, ignore=copytree_ignore_icloud)

        backup_dir: Optional[Path] = None
        if live_dir.exists():
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_dir = paths["backups"] / ts
            backup_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(live_dir), str(backup_dir))
            log("publish", f"Backed up prior live release to {backup_dir}")

        try:
            shutil.move(str(tmp_dest), str(live_dir))
            # Post-publish smoke verification on the final live path
            verify_library_dir(live_dir, update_manifest_status=False)
        except Exception as exc:
            log("publish", f"POST-PUBLISH VERIFY FAILED ({exc}); rolling back...")
            if live_dir.exists():
                safe_rmtree(live_dir)
            if backup_dir and backup_dir.exists():
                shutil.move(str(backup_dir), str(live_dir))
                log("publish", "Rollback restored previous verified release.")
            raise

    write_json_atomic(paths["reports"] / "last_publish.json", {
        "slug": slug,
        "live_dir": str(live_dir),
        "build_revision": manifest["build_revision"],
        "release_status": manifest["release_status"],
        "backup_dir": str(backup_dir) if backup_dir else None,
    })
    log("publish", f"Published '{slug}' ({manifest['release_status']}) -> {live_dir}")
    return live_dir


def rollback_live(slug: str, dest_root: Optional[Path] = None) -> Path:
    """Restore the most recent backup under .build/<slug>/backups/ to live_dir."""
    resolved_root = resolve_publish_root(dest_root)
    paths = get_build_paths(slug)
    backups_root = paths["backups"]
    if not backups_root.exists():
        raise SystemExit(f"[rollback] No backups directory found at {backups_root}")
    candidates = sorted([p for p in backups_root.iterdir() if p.is_dir()])
    if not candidates:
        raise SystemExit(f"[rollback] No backup snapshots available in {backups_root}")
    latest = candidates[-1]
    cfg = read_json(paths["config"]) if paths["config"].exists() else {}
    live_dir = resolved_root / (cfg.get("publish_dir_name") or slug)

    with publish_lock(paths["lock"], timeout_sec=5.0):
        failed_copy = backups_root / f"failed_{latest.name}"
        if live_dir.exists():
            if failed_copy.exists():
                safe_rmtree(failed_copy)
            shutil.move(str(live_dir), str(failed_copy))
        shutil.copytree(latest, live_dir, ignore=copytree_ignore_icloud)
        verify_library_dir(live_dir, update_manifest_status=False)
    log("rollback", f"Restored {latest.name} -> {live_dir}")
    return live_dir


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Atomically publish or rollback a compiled framework")
    parser.add_argument("action", choices=["publish", "rollback"])
    parser.add_argument("--slug", required=True)
    parser.add_argument("--dest-root", default=None)
    args = parser.parse_args(argv)
    dest_path = Path(args.dest_root) if args.dest_root else None
    if args.action == "publish":
        publish_staged(args.slug, dest_root=dest_path)
    else:
        rollback_live(args.slug, dest_root=dest_path)


if __name__ == "__main__":
    main()
