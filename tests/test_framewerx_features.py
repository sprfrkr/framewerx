"""Regression tests for framewerx portable defaults, visual pipeline, resumability, and hygiene."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from builder.common import check_preflight, resolve_publish_root, run_cmd
from builder.contact_sheets import generate_all_sheets
from builder.discover_youtube import infer_series
from builder.extract_visuals import build_visual_cue_regex
from builder.next_step import inspect_next_step
from builder.verify_framework import verify_library_dir

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_demo_module():
    """Import examples/synthetic-library/build_demo.py dynamically for integration testing."""
    demo_path = REPO_ROOT / "examples" / "synthetic-library" / "build_demo.py"
    spec = importlib.util.spec_from_file_location("framewerx_synthetic_demo", demo_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FramewerxFeaturesTest(unittest.TestCase):
    """Covers public-release invariants beyond the core synthetic corpus pipeline."""

    def test_resolve_publish_root_precedence(self) -> None:
        """Verify --dest-root > FRAMEWERX_LIBRARY_ROOT > ./libraries resolution."""
        with tempfile.TemporaryDirectory(prefix="cf_root_") as td:
            cli_dir = Path(td) / "cli"
            env_dir = Path(td) / "env"
            with mock.patch.dict(os.environ, {"FRAMEWERX_LIBRARY_ROOT": str(env_dir)}, clear=False):
                self.assertEqual(resolve_publish_root(cli_dir), cli_dir.resolve())
                self.assertEqual(resolve_publish_root(None), env_dir.resolve())
            env_copy = dict(os.environ)
            env_copy.pop("FRAMEWERX_LIBRARY_ROOT", None)
            with mock.patch.dict(os.environ, env_copy, clear=True):
                self.assertEqual(resolve_publish_root(None), (Path.cwd() / "libraries").resolve())

    def test_preflight_is_read_only_for_missing_dest_root(self) -> None:
        """Preflight checks the nearest existing parent without creating dest_root."""
        with tempfile.TemporaryDirectory(prefix="cf_pre_") as td:
            missing = Path(td) / "does-not-exist" / "nested-libs"
            report = check_preflight(require_yt_dlp=False, require_visual_tools=False, dest_root=missing)
            self.assertTrue(report["fts5"])
            self.assertTrue(report["publish_root_writable"])
            self.assertFalse(missing.exists())

    def test_infer_series_uses_configurable_rules(self) -> None:
        """Series labeling relies on optional framework.json rules and generic fallbacks."""
        rules = [{"match_contains": "deep dive", "series": "deep-dives-{year}"}]
        self.assertEqual(infer_series("Weekly Deep Dive: Caching", "2026-12-01", rules), "deep-dives-2026")
        self.assertEqual(infer_series("Plain Episode", "2026-12-01", rules, channel_label="Acme Lab"), "acme-lab-2026-12-01")
        self.assertEqual(infer_series("Plain Episode", "2026-12-01", rules), "videos-2026-12-01")
        self.assertEqual(infer_series("Undated Episode", "", None), "channel-videos")

    def test_publish_dir_name_decoupled_from_slug(self) -> None:
        """Optional publish_dir_name publishes and tracks live dir separately from immutable slug."""
        from builder.common import get_build_paths, read_json, safe_rmtree, write_json_atomic
        from builder.publish_framework import publish_staged, rollback_live

        demo_mod = _load_demo_module()
        with tempfile.TemporaryDirectory(prefix="fx_pubdir_") as pub_s:
            pub_root = Path(pub_s)
            demo_mod.build_synthetic_demo(dest_root=pub_root, publish=False)
            paths = get_build_paths("synthetic-demo")
            cfg = read_json(paths["config"])
            cfg["publish_dir_name"] = "custom-demo-folder"
            write_json_atomic(paths["config"], cfg)
            try:
                live_dir = publish_staged("synthetic-demo", dest_root=pub_root)
                self.assertEqual(live_dir.name, "custom-demo-folder")
                self.assertTrue((live_dir / "manifest.json").exists())
                nxt = inspect_next_step("synthetic-demo", dest_root=pub_root)
                self.assertEqual(nxt["stage"], "done")
                publish_staged("synthetic-demo", dest_root=pub_root)
                rb_dir = rollback_live("synthetic-demo", dest_root=pub_root)
                self.assertEqual(rb_dir, live_dir)
            finally:
                safe_rmtree(paths["base"])

    def test_visual_audit_note_suppresses_deictic_warning_only_when_detailed(self) -> None:
        """validate_workspace suppresses talking-head deictic warnings only with >=20 char visual_audit_note."""
        from builder.common import get_build_paths, read_json, safe_rmtree, write_json_atomic
        from builder.validate_extracts import validate_workspace

        demo_mod = _load_demo_module()
        demo_mod.build_synthetic_demo(publish=False)
        paths = get_build_paths("synthetic-demo")
        ext_path = paths["workspace"] / "insights" / "extracts" / "demo_01.json"
        try:
            ext = read_json(ext_path)
            ext["atoms"][1]["visual_dependency"] = "none"
            ext["atoms"][1]["visual_anchors"] = []
            ext["atoms"][1].pop("visual_audit_note", None)
            write_json_atomic(ext_path, ext)
            rep_warn = validate_workspace("synthetic-demo", scope="source")
            self.assertTrue(any("deictic visual wording" in w for w in rep_warn["warnings"]))

            ext["atoms"][1]["visual_audit_note"] = "Inspected kf_001.jpg; talking head only, spoken idiom with no chart."
            write_json_atomic(ext_path, ext)
            rep_ok = validate_workspace("synthetic-demo", scope="source")
            self.assertFalse(any("deictic visual wording" in w for w in rep_ok["warnings"]))
        finally:
            safe_rmtree(paths["base"])

    def test_visual_cue_regex_merges_custom_terms(self) -> None:
        """Domain-neutral deictic core matches generic cues and accepts optional extra terms."""
        default_re = build_visual_cue_regex()
        self.assertIsNotNone(default_re.search("look at this version before and after"))
        self.assertIsNone(default_re.search("check the kerning ramp here"))

        custom_re = build_visual_cue_regex(["kerning", "palette"])
        self.assertIsNotNone(custom_re.search("check the kerning ramp here"))

    def test_next_step_reports_not_initialized_for_unknown_slug(self) -> None:
        """`next` returns init stage cleanly when no build directory exists."""
        res = inspect_next_step("nonexistent-demo-slug-xyz")
        self.assertEqual(res["stage"], "init")
        self.assertTrue(any("init" in c for c in res.get("commands", [])))

    def test_synthetic_visual_demo_leading_hyphen_and_adapters(self) -> None:
        """Compile synthetic text+visual demo, test leading-hyphen IDs, visual anchors, temp guard, and optional adapters."""
        demo_mod = _load_demo_module()
        with tempfile.TemporaryDirectory(prefix="cf_demo_pub_") as pub_s, tempfile.TemporaryDirectory(prefix="cf_cwd_") as cwd_s:
            pub_root = Path(pub_s)
            cwd = Path(cwd_s)
            res = demo_mod.build_synthetic_demo(dest_root=pub_root, publish=True)
            live_dir = Path(res["live_dir"])
            qscript = str(live_dir / "scripts" / "query_atoms.py")

            # Verify `next` reports done after verified publish
            nxt = inspect_next_step("synthetic-demo", dest_root=pub_root)
            self.assertEqual(nxt["stage"], "done")

            # Leading-hyphen atom ID works on get, related, and evidence without `--`
            for subcmd in ["get", "related", "evidence"]:
                proc = run_cmd(["python3", qscript, subcmd, "-demo_02-001", "--json"], timeout_sec=15, cwd=cwd)
                self.assertEqual(proc.returncode, 0, msg=f"{subcmd} failed: {proc.stderr}")
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["slug"], "synthetic-demo")

            # Visual query surfaces visual_anchors and SHA-256 hash
            ev_proc = run_cmd(["python3", qscript, "evidence", "demo_01-002", "--json"], timeout_sec=15, cwd=cwd)
            self.assertEqual(ev_proc.returncode, 0)
            ev_data = json.loads(ev_proc.stdout)["results"][0]
            self.assertEqual(ev_data["visual_dependency"], "required")
            self.assertEqual(len(ev_data["visual_anchors"]), 1)
            self.assertTrue(ev_data["visual_anchors"][0]["asset_sha256"])

            # Contact sheets succeed cleanly when ffmpeg is installed
            if shutil.which("ffmpeg"):
                sheet_rep = generate_all_sheets("synthetic-demo", cols=2, rows=2, tile_w=160, tile_h=90, force=True)
                self.assertGreaterEqual(sheet_rep["built"], 1)
                idx_file = REPO_ROOT / ".build" / "synthetic-demo" / "tmp_sheets" / "demo_01" / "sheets_index.json"
                self.assertTrue(idx_file.exists())

            # Verify rejects stray tmp_sheets / tmp_media inside a library dir
            stray_sheets = live_dir / "tmp_sheets"
            stray_sheets.mkdir()
            with self.assertRaises(SystemExit):
                verify_library_dir(live_dir, update_manifest_status=False, dest_root=pub_root)
            shutil.rmtree(stray_sheets)

            # Agent-agnostic core verifies cleanly even when optional adapters are removed
            for rel in ["CLAUDE.md", ".cursor/rules/synthetic-demo.mdc", "cursor-rule/synthetic-demo.mdc.template"]:
                p = live_dir / rel
                if p.exists():
                    p.unlink()
            v_ok = verify_library_dir(live_dir, update_manifest_status=False, dest_root=pub_root)
            self.assertEqual(v_ok["errors"], [])

    def test_no_private_paths_or_library_names_in_repo(self) -> None:
        """Ensure packaged source and docs contain no personal paths or private library names."""
        # Join tokens so this guard does not match itself during plain grep scans.
        banned = [
            "Shannon" + "Sofield",
            "_FRAME" + "WORKS",
            "asmart" + "bear",
            "saas-email" + "-sequences",
            "nor" + "dica",
            "nf" + "x-masterclass",
            "Tom Sa" + "tori",
            "Project - " + "Frameworks",
        ]
        pattern = re.compile("|".join(re.escape(b) for b in banned), re.IGNORECASE)
        skip_dirs = {".git", ".build", "libraries", "__pycache__"}
        hits = []
        for root, dirs, files in os.walk(REPO_ROOT):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fn in files:
                p = Path(root) / fn
                if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".db", ".pyc"}:
                    continue
                try:
                    txt = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                for m in pattern.finditer(txt):
                    hits.append(f"{p.relative_to(REPO_ROOT)}: {m.group(0)}")
        self.assertEqual(hits, [], msg=f"Forbidden private strings found: {hits}")


if __name__ == "__main__":
    unittest.main()
