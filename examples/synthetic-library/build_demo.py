#!/usr/bin/env python3
"""Build, verify, evaluate, and publish the offline framewerx synthetic demo library.

Runs with zero network access and only Python 3 stdlib (plus optional ffmpeg only
when generating temporary contact sheets). Outputs go under `.build/synthetic-demo/`
and the published library is written to `--dest-root` (default `./libraries`).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

DEMO_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEMO_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from builder.anchor_extract import anchor_single_extract  # noqa: E402
from builder.common import (  # noqa: E402
    get_build_paths,
    log,
    read_json,
    resolve_publish_root,
    sha256_file,
    write_json_atomic,
    write_jsonl_atomic,
)
from builder.compile_library import compile_to_staged  # noqa: E402
from builder.evaluate_reference import evaluate_library  # noqa: E402
from builder.fetch_transcripts import format_markdown_and_cue_map, parse_vtt_cues  # noqa: E402
from builder.publish_framework import publish_staged  # noqa: E402
from builder.scaffold_framework_docs import scaffold_docs  # noqa: E402
from builder.verify_framework import verify_library_dir  # noqa: E402


def _ensure_dirs(ws: Path) -> None:
    """Create the workspace directory layout required by compile_library."""
    for rel in [
        "corpus/transcripts/raw",
        "corpus/visuals/demo_01/keyframes",
        "corpus/visuals/-demo_02/keyframes",
        "insights/extracts",
        "taxonomy",
        "analysis/playbooks",
        "analysis/fixtures",
    ]:
        (ws / rel).mkdir(parents=True, exist_ok=True)


def _ingest_local_source(
    ws: Path,
    source_id: str,
    title: str,
    date: str,
    url: str,
    vtt_path: Path,
) -> Dict[str, Any]:
    """Copy a synthetic VTT track, deduplicate rolling cues, and emit catalog entry."""
    raw_dest = ws / "corpus" / "transcripts" / "raw" / vtt_path.name
    shutil.copy2(vtt_path, raw_dest)
    raw_text = raw_dest.read_text(encoding="utf-8")
    raw_sha = sha256_file(raw_dest)

    source = {
        "id": source_id,
        "kind": "synthetic_video",
        "title": title,
        "date": date,
        "url": url,
        "series": "synthetic-demo",
        "fetch_status": "fetched",
        "in_scope": True,
    }
    cues = parse_vtt_cues(raw_text)
    md_text, cues_doc, word_count, flags = format_markdown_and_cue_map(
        source=source,
        cues=cues,
        caption_type="synthetic",
        caption_lang="en",
        raw_sha256=raw_sha,
    )
    md_path = ws / "corpus" / "transcripts" / f"{source_id}.md"
    cues_path = ws / "corpus" / "transcripts" / f"{source_id}.cues.json"
    md_path.write_text(md_text, encoding="utf-8")
    write_json_atomic(cues_path, cues_doc)
    clean_sha = sha256_file(md_path)

    source.update({
        "caption_type": "synthetic",
        "caption_lang": "en",
        "raw_path": f"corpus/transcripts/raw/{vtt_path.name}",
        "raw_sha256": raw_sha,
        "local_path": f"corpus/transcripts/{source_id}.md",
        "cues_path": f"corpus/transcripts/{source_id}.cues.json",
        "clean_sha256": clean_sha,
        "word_count": word_count,
        "cue_count": len(cues_doc.get("cues", [])),
        "quality_flags": flags,
        "visual_index_path": f"corpus/visuals/{source_id}/visual_index.json",
    })
    return source


def _install_visual_asset(ws: Path, source_id: str, src_jpeg: Path, dest_name: str, ts_sec: float, ocr_hint: str) -> Dict[str, Any]:
    """Copy a tiny committed JPEG fixture and write its visual_index.json entry."""
    rel_path = f"corpus/visuals/{source_id}/keyframes/{dest_name}"
    dest = ws / rel_path
    shutil.copy2(src_jpeg, dest)
    entry = {
        "asset_path": rel_path,
        "asset_sha256": sha256_file(dest),
        "frame_source": "keyframe",
        "timestamp_sec": ts_sec,
        "width": 160,
        "height": 90,
        "bytes": dest.stat().st_size,
        "ocr_text_hint": ocr_hint,
    }
    write_json_atomic(
        ws / "corpus" / "visuals" / source_id / "visual_index.json",
        {"source_id": source_id, "keyframes": [entry]},
    )
    return entry


def build_synthetic_demo(dest_root: Path | None = None, publish: bool = True) -> Dict[str, Any]:
    """Populate `.build/synthetic-demo/`, anchor, compile, verify, evaluate, and optionally publish."""
    cfg = read_json(DEMO_DIR / "framework.json")
    slug = cfg["slug"]
    paths = get_build_paths(slug)
    ws = paths["workspace"]

    # Start cleanly so repeated demo runs stay deterministic
    if paths["base"].exists():
        shutil.rmtree(paths["base"])
    paths["config"].parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(paths["config"], cfg)
    _ensure_dirs(ws)

    log("demo", f"Ingesting synthetic VTT sources into {ws}")
    s1 = _ingest_local_source(
        ws=ws,
        source_id="demo_01",
        title="Readable Field Checklists and Status Indicators",
        date="2026-12-01",
        url="https://example.com/framewerx-demo/watch?v=demo_01",
        vtt_path=DEMO_DIR / "raw_vtt" / "demo_01.en.vtt",
    )
    s2 = _ingest_local_source(
        ws=ws,
        source_id="-demo_02",
        title="Batch Delete Safety and Staging Rollbacks",
        date="2026-12-10",
        url="https://example.com/framewerx-demo/watch?v=-demo_02",
        vtt_path=DEMO_DIR / "raw_vtt" / "-demo_02.en.vtt",
    )

    v1 = _install_visual_asset(ws, "demo_01", DEMO_DIR / "assets" / "frame_001.jpg", "kf_001.jpg", 8.0, "Contrast indicator 4.8:1 PASS")
    v2 = _install_visual_asset(ws, "-demo_02", DEMO_DIR / "assets" / "frame_002.jpg", "kf_001.jpg", 12.0, "Staging rollback toggle ON")

    write_json_atomic(ws / "corpus" / "catalog.json", {
        "schema_version": "1.0.0",
        "slug": slug,
        "title": cfg["title"],
        "channel_id": cfg["channel_id"],
        "window": cfg["window"],
        "sources": [s1, s2],
        "exclusions": [],
    })
    (ws / "corpus" / "source-reconciliation.md").write_text(
        "# Source Reconciliation (`synthetic-demo`)\n\nTwo synthetic sources included (`demo_01`, `-demo_02`). Zero network calls.\n",
        encoding="utf-8",
    )
    (ws / "corpus" / "gaps.md").write_text(
        "# Caption Gaps (`synthetic-demo`)\n\nNo missing captions. Both sources use synthetic local WebVTT fixtures.\n",
        encoding="utf-8",
    )

    log("demo", "Writing reviewed synthetic extracts (with visual_anchors and spoken-vs-screen note)")
    ext1 = {
        "schema_version": "1.0.0",
        "source_id": "demo_01",
        "source_url": s1["url"],
        "source_date": s1["date"],
        "source_title": s1["title"],
        "word_count": s1["word_count"],
        "clean_sha256": s1["clean_sha256"],
        "prompt_version": "1.0.0",
        "second_pass": True,
        "review_status": "reviewed",
        "reviewer_note": "Synthetic reviewed fixture for offline demo and CI.",
        "extraction_note": "Pass 1 mapped cues 0..end; Pass 2 recorded the spoken 3.1:1 vs on-screen 4.8:1 discrepancy inside visual_anchors.",
        "zero_claim_rationale": None,
        "section_coverage": [
            {"section": "intro-and-errors", "cue_start": 0, "cue_end": 1, "disposition": "covered", "covered_atom_ids": ["demo_01-001"]},
            {"section": "indicator-panel", "cue_start": 2, "cue_end": 3, "disposition": "covered", "covered_atom_ids": ["demo_01-002"]},
            {"section": "undo-vs-modal", "cue_start": 4, "cue_end": 4, "disposition": "covered", "covered_atom_ids": ["demo_01-003"]},
        ],
        "atoms": [
            {
                "id": "demo_01-001",
                "source_id": "demo_01",
                "kind": "anti-pattern",
                "status": "active",
                "revision": 1,
                "title": "Actionless error banners",
                "home": "interfaces/feedback",
                "statement": "Never publish an error banner that states a failure without naming the concrete next user action.",
                "nuance": "Applies to user-facing validation and operational failure notices.",
                "boundary": "Skip retry instructions when the failure requires operator intervention outside user control.",
                "mechanism": "Actionable copy shortens recovery time and prevents repeated failed submissions.",
                "operator_test": "Check whether each error state names one specific next step the reader can execute immediately.",
                "quote": "Never publish an error banner without naming the next user action.",
                "evidence_spans": [{"quote": "Never publish an error banner without naming the next user action.", "role": "primary"}],
                "evidence_type": "recommendation",
                "speaker": "Host",
                "speaker_role": "host",
                "caption_type": "synthetic",
                "question_phrases": ["what makes a good error message", "error banner without next step"],
                "aliases": ["actionable errors"],
                "concepts": ["error banner", "recovery copy"],
                "applicability": {"context": ["user-facing UI"], "medium": ["web", "cli"]},
                "visual_dependency": "none",
                "visual_anchors": [],
                "implements_insights": [],
                "implemented_by_tactics": [],
            },
            {
                "id": "demo_01-002",
                "source_id": "demo_01",
                "kind": "tactic",
                "status": "active",
                "revision": 1,
                "title": "Verify rendered status panel against script",
                "home": "verification/visual-checks",
                "statement": "Inspect the rendered status indicator panel before shipping instead of trusting spoken or drafted numbers.",
                "nuance": "Spoken narration can lag behind the rendered screen value.",
                "boundary": "Required when a screen measurement or threshold determines pass/fail release status.",
                "mechanism": "Direct inspection catches script-to-screen drift before users see incorrect guidance.",
                "operator_test": "Compare the drafted value against the rendered frame or live DOM before marking release checks passed.",
                "quote": "Look at this screen: the contrast ratio sits at 3.1:1 in the spoken script.",
                "evidence_spans": [
                    {"quote": "Look at this screen: the contrast ratio sits at 3.1:1 in the spoken script.", "role": "primary"},
                    {"quote": "Wait, always verify the rendered indicator panel before shipping a release.", "role": "qualifier"},
                ],
                "evidence_type": "recommendation",
                "speaker": "Host",
                "speaker_role": "host",
                "caption_type": "synthetic",
                "question_phrases": ["spoken value differs from rendered screen", "verify contrast ratio panel"],
                "aliases": ["screen verification", "spoken vs screen"],
                "concepts": ["contrast ratio", "visual check"],
                "applicability": {"context": ["release verification"], "medium": ["video", "ui"]},
                "visual_dependency": "required",
                "visual_anchors": [
                    {
                        "asset_path": v1["asset_path"],
                        "asset_sha256": v1["asset_sha256"],
                        "frame_source": "keyframe",
                        "timestamp_sec": 8.0,
                        "role": "primary",
                        "observed_on_screen": "Synthetic status panel placeholder card showing a verified indicator pass state.",
                        "on_screen_text": "Contrast indicator 4.8:1 PASS",
                        "visual_diff_note": "Spoken script states 3.1:1 while the rendered indicator fixture records 4.8:1 PASS.",
                    }
                ],
                "implements_insights": [],
                "implemented_by_tactics": [],
            },
            {
                "id": "demo_01-003",
                "source_id": "demo_01",
                "kind": "anti-pattern",
                "status": "active",
                "revision": 1,
                "title": "Unnecessary modals for reversible edits",
                "home": "interfaces/safety",
                "statement": "Avoid adding confirmation modals when an undo action already reverses the edit cleanly.",
                "nuance": "Applies only to safely reversible actions.",
                "boundary": "Keep explicit confirmation for irreversible deletes or external side effects.",
                "mechanism": "Extra dialogs create habitual clicking that weakens warnings on truly dangerous actions.",
                "operator_test": "Confirm whether the operation supports instant state rollback before removing its modal.",
                "quote": "Stop adding extra confirmation modals when an undo action reverses the edit safely.",
                "evidence_spans": [{"quote": "Stop adding extra confirmation modals when an undo action reverses the edit safely.", "role": "primary"}],
                "evidence_type": "recommendation",
                "speaker": "Host",
                "speaker_role": "host",
                "caption_type": "synthetic",
                "question_phrases": ["should I add a confirmation modal", "undo vs confirm dialog"],
                "aliases": ["modal fatigue"],
                "concepts": ["confirmation modal", "undo"],
                "applicability": {"context": ["reversible edits"], "medium": ["web", "desktop"]},
                "visual_dependency": "none",
                "visual_anchors": [],
                "implements_insights": [],
                "implemented_by_tactics": [],
            },
        ],
        "rejects": [
            {"reason": "filler", "excerpt": "Welcome back before we begin today we cover readable field checklists.", "cue_start": 0, "cue_end": 0}
        ],
    }

    ext2 = {
        "schema_version": "1.0.0",
        "source_id": "-demo_02",
        "source_url": s2["url"],
        "source_date": s2["date"],
        "source_title": s2["title"],
        "word_count": s2["word_count"],
        "clean_sha256": s2["clean_sha256"],
        "prompt_version": "1.0.0",
        "second_pass": True,
        "review_status": "reviewed",
        "reviewer_note": "Synthetic reviewed fixture verifying leading-hyphen source IDs.",
        "extraction_note": "Pass 1 mapped cues 0..2; Pass 2 preserved host/guest qualification splitting irreversible vs staging-rollback deletes.",
        "zero_claim_rationale": None,
        "section_coverage": [
            {"section": "batch-delete-safety", "cue_start": 0, "cue_end": 2, "disposition": "covered", "covered_atom_ids": ["-demo_02-001", "-demo_02-002"]},
        ],
        "atoms": [
            {
                "id": "-demo_02-001",
                "source_id": "-demo_02",
                "kind": "tactic",
                "status": "active",
                "revision": 1,
                "title": "Dry-run preview for irreversible batch deletes",
                "home": "operations/batch-safety",
                "statement": "Run a dry-run preview before deleting records whenever the batch job cannot roll back automatically.",
                "nuance": "Qualified by host after guest noted idempotent staging tables.",
                "boundary": "Required for irreversible production deletes; optional when automatic rollback staging is active.",
                "mechanism": "Previewing affected IDs exposes faulty predicates before data loss occurs.",
                "operator_test": "Verify whether the delete script prints affected record counts without mutating state.",
                "quote": "Always run a dry-run preview before deleting records in a batch job.",
                "evidence_spans": [
                    {"quote": "Always run a dry-run preview before deleting records in a batch job.", "role": "primary"},
                    {"quote": "require manual preview only when deletes cannot be rolled back automatically.", "role": "qualifier"},
                ],
                "evidence_type": "recommendation",
                "speaker": "Host",
                "speaker_role": "host",
                "caption_type": "synthetic",
                "question_phrases": ["how to make batch deletes safe", "when is dry run preview required"],
                "aliases": ["preview delete"],
                "concepts": ["dry-run preview", "batch delete"],
                "applicability": {"context": ["irreversible operations"], "medium": ["cli", "backend"]},
                "visual_dependency": "none",
                "visual_anchors": [],
                "implements_insights": [],
                "implemented_by_tactics": [],
            },
            {
                "id": "-demo_02-002",
                "source_id": "-demo_02",
                "kind": "diagnostic",
                "status": "active",
                "revision": 1,
                "title": "Idempotent staging rollback exception",
                "home": "operations/batch-safety",
                "statement": "Manual preview steps can be skipped when the queue executes inside idempotent staging tables with automatic rollback.",
                "nuance": "Guest counter-condition accepted by the host in cue 2.",
                "boundary": "Only holds when rollback is tested, atomic, and enabled for the full job scope.",
                "mechanism": "Atomic staging swap isolates destructive writes until verification passes.",
                "operator_test": "Confirm failed jobs restore the prior table state cleanly without manual recovery.",
                "quote": "Skip the manual preview step when the queue uses idempotent staging tables with automatic rollback.",
                "evidence_spans": [{"quote": "Skip the manual preview step when the queue uses idempotent staging tables with automatic rollback.", "role": "primary"}],
                "evidence_type": "recommendation",
                "speaker": "Guest",
                "speaker_role": "guest",
                "caption_type": "synthetic",
                "question_phrases": ["skip manual delete preview with rollback", "idempotent staging queue"],
                "aliases": ["staging rollback"],
                "concepts": ["automatic rollback", "staging table"],
                "applicability": {"context": ["reversible staging queues"], "medium": ["backend"]},
                "visual_dependency": "helpful",
                "visual_anchors": [
                    {
                        "asset_path": v2["asset_path"],
                        "asset_sha256": v2["asset_sha256"],
                        "frame_source": "keyframe",
                        "timestamp_sec": 12.0,
                        "role": "ui_setting",
                        "observed_on_screen": "Synthetic staging rollback configuration placeholder card showing toggle enabled.",
                        "on_screen_text": "Staging rollback toggle ON",
                    }
                ],
                "implements_insights": [],
                "implemented_by_tactics": [],
            },
        ],
        "rejects": [],
    }

    write_json_atomic(ws / "insights" / "extracts" / "demo_01.json", ext1)
    write_json_atomic(ws / "insights" / "extracts" / "-demo_02.json", ext2)

    anchor_single_extract(slug, "demo_01")
    anchor_single_extract(slug, "-demo_02")

    write_jsonl_atomic(ws / "insights" / "relations.jsonl", [
        {
            "from_id": "-demo_02-002",
            "to_id": "-demo_02-001",
            "relation": "qualifies",
            "reason": "Staging rollback narrows when manual dry-run preview is required.",
            "origin": "curated",
        },
        {
            "from_id": "demo_01-003",
            "to_id": "-demo_02-001",
            "relation": "contrasts",
            "reason": "Reversible undo skips friction while irreversible deletes keep preview checks.",
            "origin": "curated",
        },
    ])
    write_jsonl_atomic(ws / "insights" / "patterns.jsonl", [])
    write_jsonl_atomic(ws / "insights" / "reconciliation.jsonl", [
        {
            "id": "rec-preview-vs-rollback",
            "title": "Manual dry-run preview vs automatic staging rollback",
            "atom_ids": ["-demo_02-001", "-demo_02-002"],
            "apparent_tension": "Host initially mandates dry-run preview for every batch delete while guest skips it.",
            "separating_condition": "Whether atomic rollback staging is active and tested for the job.",
            "resolution_status": "conditional_split",
            "discriminating_evidence": "Check whether failed batch runs restore prior state automatically.",
            "do_not_average": "Keep preview mandatory for irreversible deletes; allow skipping only with verified rollback.",
        },
    ])
    write_json_atomic(ws / "taxonomy" / "concepts.json", {
        "schema_version": "1.0.0",
        "concepts": [
            {
                "concept": "error banner",
                "definition": "User-facing notice that reports a failure alongside the next recovery step.",
                "aliases": ["actionable error", "recovery copy"],
                "symptom_phrases": ["users see a failure message and do not know what to do"],
                "confused_with": [{"term": "stack trace", "distinction": "Stack traces aid debugging; error banners guide user recovery."}],
                "primary_homes": ["interfaces/feedback"],
                "anchor_atom_ids": ["demo_01-001"],
            },
            {
                "concept": "dry-run preview",
                "definition": "Non-destructive run showing records affected before deleting them.",
                "aliases": ["preview delete"],
                "symptom_phrases": ["batch delete removed unexpected rows"],
                "confused_with": [{"term": "confirmation modal", "distinction": "Modals confirm intent; dry-run previews enumerate exact affected records."}],
                "primary_homes": ["operations/batch-safety"],
                "anchor_atom_ids": ["-demo_02-001", "-demo_02-002"],
            },
        ],
    })
    write_json_atomic(ws / "analysis" / "routes.json", {
        "schema_version": "1.0.0",
        "symptom_routes": [
            {
                "id": "route-error-recovery",
                "title": "Actionless error banners",
                "example_questions": ["Users hit an error message and do not know what to do next"],
                "trigger_terms": ["error banner", "next step", "recovery copy", "error notice"],
                "homes": ["interfaces/feedback"],
                "first_read_ids": ["demo_01-001"],
                "playbook": None,
                "related_routes": [],
            },
            {
                "id": "route-batch-safety",
                "title": "Batch delete safety and confirmation modals",
                "example_questions": ["Should we run a dry-run preview before deleting records?", "Undo vs confirmation modal"],
                "trigger_terms": ["batch delete", "dry-run", "rollback", "confirmation modal", "undo"],
                "homes": ["operations/batch-safety", "interfaces/safety"],
                "first_read_ids": ["-demo_02-001", "-demo_02-002", "demo_01-003"],
                "playbook": None,
                "related_routes": [],
            },
        ],
        "task_routes": [
            {
                "id": "task-visual-verify",
                "title": "Verify rendered status panel against script",
                "example_questions": ["Spoken value differs from rendered indicator on screen"],
                "trigger_terms": ["contrast ratio", "rendered panel", "spoken", "screen", "indicator"],
                "homes": ["verification/visual-checks"],
                "first_read_ids": ["demo_01-002"],
                "playbook": None,
                "related_routes": [],
            },
        ],
    })
    (ws / "analysis" / "fixtures" / "sample-output.md").write_text(
        "# Sample Output (`synthetic-demo`)\n\nSee `synthetic-demo:-demo_02-001` vs `synthetic-demo:-demo_02-002`.\n",
        encoding="utf-8",
    )

    compile_to_staged(slug)
    scaffold_docs(
        slug,
        target_dir=paths["staged"],
        dest_root=dest_root,
        curated_caveats=(
            "- This synthetic demo uses original placeholder WebVTT files and 312-byte JPEG fixtures (zero network calls).\n"
            "- `demo_01-002` demonstrates a deliberate spoken-vs-screen discrepancy (spoken `3.1:1` vs rendered fixture `4.8:1 PASS`) stored in `visual_anchors[].visual_diff_note`.\n"
            "- `-demo_02` demonstrates leading-hyphen YouTube video ID handling on `get`, `related`, and `evidence`."
        ),
    )
    verify_res = verify_library_dir(paths["staged"], update_manifest_status=True, dest_root=dest_root)
    if verify_res.get("errors"):
        raise SystemExit(f"[demo] Staging verify failed: {verify_res['errors']}")

    eval_file = REPO_ROOT / "evaluations" / "synthetic-eval-candidates.json"
    if eval_file.exists():
        eval_res = evaluate_library(slug, eval_file, target_dir=paths["staged"])
        log(
            "demo",
            f"Evaluation score: {eval_res.get('hits_top5')}/{eval_res.get('positive_scored')} "
            f"negative_controls={len(eval_res.get('negative_controls', []))}",
        )

    if publish:
        resolved_dest = resolve_publish_root(dest_root)
        live_dir = publish_staged(slug, dest_root=resolved_dest)
        log("demo", f"Published synthetic-demo to {live_dir}")
        return {"status": "published", "live_dir": str(live_dir)}

    log("demo", f"Verified staged synthetic-demo at {paths['staged']}")
    return {"status": "staged_verified", "staged_dir": str(paths["staged"])}


def main(argv: List[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build and verify the offline synthetic framewerx demo library")
    parser.add_argument("--dest-root", type=Path, default=None, help="Publish root (default: FRAMEWERX_LIBRARY_ROOT or ./libraries)")
    parser.add_argument("--staged-only", action="store_true", help="Compile and verify in .build/synthetic-demo/staged/ without publishing")
    args = parser.parse_args(argv)
    build_synthetic_demo(dest_root=args.dest_root, publish=not args.staged_only)


if __name__ == "__main__":
    main()
