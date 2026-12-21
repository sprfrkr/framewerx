"""
Offline end-to-end test suite for framewerx builder & reference engine.

Exercises:
  - Preview & idempotent initialization
  - Rolling VTT cleanup, HTML entity decoding, deliberate repetition & offset round-tripping
  - Negative validation gates (bad quotes, swapped timestamps, circular requires)
  - Legacy retrieval failure-mode regressions (reverse edges, cross-home, distinct counts)
  - SQLite FTS5 weighted search, punctuation safety, retired IDs, namespace mismatch,
    degraded JSONL fallback, deterministic rebuilds, and atomic publish + rollback
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from builder.common import BUILD_WORK_ROOT, check_preflight, extract_clean_body, read_json, run_cmd, safe_rmtree, write_json_atomic, write_jsonl_atomic
from builder.compile_library import compile_to_staged
from builder.discover_youtube import discover_youtube_channel, list_channel_candidates
from builder.evaluate_reference import evaluate_library
from builder.fetch_transcripts import fetch_all_transcripts
from builder.init_framework import init_workspace
from builder.prepare_extraction_batches import prepare_batches
from builder.publish_framework import publish_staged, rollback_live
from builder.scaffold_framework_docs import scaffold_docs
from builder.validate_extracts import validate_workspace
from builder.verify_framework import verify_library_dir

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SYN_FIXTURE = FIXTURES_DIR / "synthetic_corpus"


def _make_span(clean_body: str, quote: str, cue_idx: int, start_sec: float, end_sec: float, url: str, role: str = "primary") -> dict:
    """Helper to build a verified exact-offset evidence span against clean_body."""
    c0 = clean_body.index(quote)
    c1 = c0 + len(quote)
    return {
        "quote": quote,
        "cue_start": cue_idx,
        "cue_end": cue_idx,
        "start_sec": start_sec,
        "end_sec": end_sec,
        "clean_char_start": c0,
        "clean_char_end": c1,
        "timestamp_url": f"{url}?t={int(start_sec)}",
        "role": role,
    }


class TestBuilderPipeline(unittest.TestCase):
    slug = "synthetic-test"

    def setUp(self) -> None:
        self.build_dir = BUILD_WORK_ROOT / self.slug
        safe_rmtree(self.build_dir)

    def tearDown(self) -> None:
        safe_rmtree(self.build_dir)

    def _setup_synthetic_workspace(self) -> Path:
        check_preflight(require_yt_dlp=False)
        # 1. Verify preview creates nothing
        prev = init_workspace(
            slug=self.slug,
            title="Synthetic Pipeline Test Library",
            domain_description="Synthetic test corpus",
            adapter="local_transcripts",
            source_url="https://example.com/synthetic",
            days=70,
            as_of="2026-12-18T14:56:00Z",
            preview=True,
        )
        self.assertEqual(prev["operation"], "preview")
        self.assertFalse(self.build_dir.exists())

        # 2. Real init
        init_workspace(
            slug=self.slug,
            title="Synthetic Pipeline Test Library",
            domain_description="Synthetic test corpus",
            adapter="local_transcripts",
            source_url="https://example.com/synthetic",
            days=70,
            as_of="2026-12-18T14:56:00Z",
        )
        ws = self.build_dir / "workspace"

        # Copy synthetic VTT files & write deterministic local catalog
        raw_dst = ws / "corpus" / "transcripts" / "raw"
        for vtt in (SYN_FIXTURE / "raw_vtt").glob("*.vtt"):
            shutil.copy2(vtt, raw_dst / vtt.name)

        catalog = {
            "schema_version": "1.0.0",
            "slug": self.slug,
            "channel_id": "UCSYNTHETIC000000000001",
            "frozen_at_utc": "2026-12-18T14:56:00Z",
            "window": {"mode": "explicit_dates", "since_utc": "2026-10-09T14:56:00Z", "until_utc": "2026-12-18T14:56:00Z"},
            "sources": [
                {"id": "syn_overlap_01", "kind": "video", "title": "Synthetic Overlap Talk", "url": "https://example.com/syn/1", "date": "2026-12-15", "duration_seconds": 300, "fetch_status": "pending", "extract_status": "pending"},
                {"id": "syn_qual_02", "kind": "video", "title": "Synthetic Qualification Talk", "url": "https://example.com/syn/2", "date": "2026-12-10", "duration_seconds": 300, "fetch_status": "pending", "extract_status": "pending"},
                {"id": "syn_empty_03", "kind": "video", "title": "Synthetic Promo Filler Talk", "url": "https://example.com/syn/3", "date": "2026-12-05", "duration_seconds": 60, "fetch_status": "pending", "extract_status": "pending"},
                {"id": "syn_legacy_04", "kind": "video", "title": "Synthetic Legacy Regression Talk", "url": "https://example.com/syn/4", "date": "2026-12-01", "duration_seconds": 300, "fetch_status": "pending", "extract_status": "pending"},
            ],
            "excluded": [],
        }
        write_json_atomic(ws / "corpus" / "catalog.json", catalog)
        (ws / "corpus" / "source-reconciliation.md").write_text("# Synthetic Reconciliation\n\nAll 4 synthetic fixtures included.\n", encoding="utf-8")

        fetch_all_transcripts(self.slug)
        return ws

    def _populate_valid_extracts_and_synthesis(self, ws: Path) -> None:
        cat = read_json(ws / "corpus" / "catalog.json")
        by_id = {s["id"]: s for s in cat["sources"]}

        # Extract 1: syn_overlap_01
        b1, _ = extract_clean_body(ws / by_id["syn_overlap_01"]["local_path"])
        c1 = read_json(ws / by_id["syn_overlap_01"]["cues_path"])["cues"]
        q1a = "Do not optimize clicks before activation."
        q1b = "The viral formula is K = i * c where i is invites per user and c is conversion rate of invited users to active retained users."
        write_json_atomic(ws / "insights" / "extracts" / "syn_overlap_01.json", {
            "schema_version": "1.0.0",
            "source_id": "syn_overlap_01",
            "source_url": by_id["syn_overlap_01"]["url"],
            "source_date": by_id["syn_overlap_01"]["date"],
            "source_title": by_id["syn_overlap_01"]["title"],
            "word_count": by_id["syn_overlap_01"]["word_count"],
            "clean_sha256": by_id["syn_overlap_01"]["clean_sha256"],
            "prompt_version": "1.0.0",
            "second_pass": True,
            "review_status": "reviewed",
            "extraction_note": "Pass 2 verified rolling overlap removal left PMF & CAC, negation, formula, and repeated payback line intact.",
            "section_coverage": [{"section": "full", "cue_start": 0, "cue_end": len(c1) - 1, "disposition": "covered", "covered_atom_ids": ["syn_overlap_01-001", "syn_overlap_01-002"]}],
            "atoms": [
                {
                    "id": "syn_overlap_01-001",
                    "source_id": "syn_overlap_01",
                    "kind": "anti-pattern",
                    "status": "active",
                    "revision": 1,
                    "title": "Do not optimize clicks before activation",
                    "home": "activation/first-value",
                    "statement": "Avoid optimizing top-of-funnel ad clicks before verifying activation in the product.",
                    "nuance": "Applies while activation tracking or early onboarding is unproven.",
                    "boundary": "Does not prohibit ad testing after activation cohorts stabilize.",
                    "mechanism": "Unactivated signups churn regardless of acquisition volume.",
                    "operator_test": "Confirm whether activated conversion rate is measured before running click experiments.",
                    "quote": q1a,
                    "evidence_spans": [_make_span(b1, q1a, 2, c1[2]["start_sec"], c1[2]["end_sec"], by_id["syn_overlap_01"]["url"])],
                    "evidence_type": "recommendation",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["Should we optimize ad clicks before fixing onboarding?"],
                    "concepts": ["activation", "pmf"],
                    "applicability": {"stage": ["pre-pmf"], "customer": [], "motion": [], "funding": []},
                    "implements_insights": [],
                    "implemented_by_tactics": [],
                },
                {
                    "id": "syn_overlap_01-002",
                    "source_id": "syn_overlap_01",
                    "kind": "metric",
                    "status": "active",
                    "revision": 1,
                    "title": "Viral coefficient formula K = i * c",
                    "home": "growth/virality",
                    "statement": "Viral factor K equals invites sent per user multiplied by invited-to-active retained conversion rate.",
                    "nuance": "Count active retained conversions, not raw invite sends.",
                    "boundary": "Measures referral loop propagation, not intrinsic product network effects.",
                    "mechanism": "Separates invite volume from recipient activation quality.",
                    "operator_test": "Multiply invites per user by fraction of recipients who reach retained active status.",
                    "quote": q1b,
                    "evidence_spans": [_make_span(b1, q1b, 4, c1[4]["start_sec"], c1[4]["end_sec"], by_id["syn_overlap_01"]["url"])],
                    "evidence_type": "definition",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["How is viral coefficient measured accurately?"],
                    "concepts": ["viral coefficient", "network effects"],
                    "applicability": {"stage": [], "customer": [], "motion": [], "funding": []},
                    "implements_insights": [],
                    "implemented_by_tactics": [],
                },
            ],
            "rejects": [{"reason": "filler", "excerpt": "Welcome back everybody before we dive in", "cue_start": 0, "cue_end": 0}],
        })

        # Extract 2: syn_qual_02 (two spans: primary rule + later qualifier)
        b2, _ = extract_clean_body(ws / by_id["syn_qual_02"]["local_path"])
        c2 = read_json(ws / by_id["syn_qual_02"]["cues_path"])["cues"]
        q2a = "Host: Always launch in one dense neighborhood before expanding to other cities."
        q2b = "Host: Good point — concentrate density only once supply and demand match within the same geography or vertical."
        write_json_atomic(ws / "insights" / "extracts" / "syn_qual_02.json", {
            "schema_version": "1.0.0",
            "source_id": "syn_qual_02",
            "source_url": by_id["syn_qual_02"]["url"],
            "source_date": by_id["syn_qual_02"]["date"],
            "source_title": by_id["syn_qual_02"]["title"],
            "word_count": by_id["syn_qual_02"]["word_count"],
            "clean_sha256": by_id["syn_qual_02"]["clean_sha256"],
            "prompt_version": "1.0.0",
            "second_pass": True,
            "review_status": "reviewed",
            "extraction_note": "Pass 2 attached late qualifier span at 60s and recorded guest disagreement on global async APIs.",
            "section_coverage": [{"section": "full", "cue_start": 0, "cue_end": len(c2) - 1, "disposition": "covered", "covered_atom_ids": ["syn_qual_02-001"]}],
            "atoms": [{
                "id": "syn_qual_02-001",
                "source_id": "syn_qual_02",
                "kind": "tactic",
                "status": "active",
                "revision": 1,
                "title": "Concentrate geographic density when matching is local",
                "home": "network-effects/cold-start",
                "statement": "Concentrate launch density inside one geography or vertical only when supply and demand must match locally.",
                "nuance": "Guest challenged blanket city-by-city rule for global async APIs; host narrowed rule at 1:00.",
                "boundary": "Blocked when product has zero local supply constraint (e.g., global async developer API).",
                "mechanism": "Local density drives matching liquidity; global async tools pool across borders.",
                "operator_test": "Test whether buyer satisfaction depends on nearby physical/vertical supply.",
                "quote": q2a,
                "evidence_spans": [
                    _make_span(b2, q2a, 0, c2[0]["start_sec"], c2[0]["end_sec"], by_id["syn_qual_02"]["url"], role="primary"),
                    _make_span(b2, q2b, 2, c2[2]["start_sec"], c2[2]["end_sec"], by_id["syn_qual_02"]["url"], role="qualifier"),
                ],
                "evidence_type": "recommendation",
                "speaker": "Host & Guest",
                "speaker_role": "host",
                "caption_type": "synthetic",
                "evidence_group": "case_uber_sf",
                "question_phrases": ["One city is active and four are empty; should we concentrate?"],
                "concepts": ["local density", "cold start"],
                "applicability": {"stage": ["pre-pmf"], "customer": ["marketplace"], "motion": [], "funding": []},
                "implements_insights": [],
                "implemented_by_tactics": [],
            }],
            "rejects": [],
        })

        # Extract 3: syn_empty_03 (legitimate zero-claim source)
        c3 = read_json(ws / by_id["syn_empty_03"]["cues_path"])["cues"]
        write_json_atomic(ws / "insights" / "extracts" / "syn_empty_03.json", {
            "schema_version": "1.0.0",
            "source_id": "syn_empty_03",
            "source_url": by_id["syn_empty_03"]["url"],
            "source_date": by_id["syn_empty_03"]["date"],
            "source_title": by_id["syn_empty_03"]["title"],
            "word_count": by_id["syn_empty_03"]["word_count"],
            "clean_sha256": by_id["syn_empty_03"]["clean_sha256"],
            "prompt_version": "1.0.0",
            "second_pass": True,
            "review_status": "reviewed",
            "extraction_note": "Pass 2 confirmed entire clip is channel CTA and sponsor promo with zero operational claims.",
            "zero_claim_rationale": "Clip contains only subscribe CTA and sponsor outro.",
            "section_coverage": [{"section": "full", "cue_start": 0, "cue_end": len(c3) - 1, "disposition": "non_claim", "covered_atom_ids": []}],
            "atoms": [],
            "rejects": [{"reason": "promotion", "excerpt": "smash subscribe and check out our newsletter link", "cue_start": 0, "cue_end": 1}],
        })

        # Extract 4: syn_legacy_04 (reproduces reg02 reverse edge, reg03 cross-home, reg05 rare caveat)
        b4, _ = extract_clean_body(ws / by_id["syn_legacy_04"]["local_path"])
        c4 = read_json(ws / by_id["syn_legacy_04"]["cues_path"])["cues"]
        q4a = "Stop using speculative 10-year LTV as an acquisition spend cap because lifetime inputs shift unpredictably."
        q4b = "Instead use CAC payback months over gross profit MRR to cap acquisition spend safely."
        q4c = "Watch your revenue ceiling where monthly churn dollars equal monthly new MRR, unless net revenue retention reaches 100 percent."
        q4d = "A year of winning homepage A/B tests with flat overall conversion means your sample traffic is the wrong buyer segment."
        write_json_atomic(ws / "insights" / "extracts" / "syn_legacy_04.json", {
            "schema_version": "1.0.0",
            "source_id": "syn_legacy_04",
            "source_url": by_id["syn_legacy_04"]["url"],
            "source_date": by_id["syn_legacy_04"]["date"],
            "source_title": by_id["syn_legacy_04"]["title"],
            "word_count": by_id["syn_legacy_04"]["word_count"],
            "clean_sha256": by_id["syn_legacy_04"]["clean_sha256"],
            "prompt_version": "1.0.0",
            "second_pass": True,
            "review_status": "reviewed",
            "extraction_note": "Pass 2 split LTV warning, payback replacement, NRR ceiling boundary, and A/B segment diagnosis.",
            "section_coverage": [{"section": "full", "cue_start": 0, "cue_end": len(c4) - 1, "disposition": "covered", "covered_atom_ids": ["syn_legacy_04-001", "syn_legacy_04-002", "syn_legacy_04-003", "syn_legacy_04-004"]}],
            "atoms": [
                {
                    "id": "syn_legacy_04-001",
                    "source_id": "syn_legacy_04",
                    "kind": "anti-pattern",
                    "status": "active",
                    "revision": 1,
                    "title": "Do not use speculative LTV as an acquisition spend cap",
                    "home": "metrics/unit-math",
                    "statement": "Avoid treating multi-year LTV estimates as a fixed acquisition spend cap when inputs fluctuate.",
                    "nuance": "Addresses LTV:CAC used to justify long payback early.",
                    "boundary": "Applies especially when gross margin, MRR mix, and churn are unstable.",
                    "mechanism": "Multiplying three moving forecasts compounds error.",
                    "operator_test": "Check whether margin or churn moved materially over the last year.",
                    "quote": q4a,
                    "evidence_spans": [_make_span(b4, q4a, 0, c4[0]["start_sec"], c4[0]["end_sec"], by_id["syn_legacy_04"]["url"])],
                    "evidence_type": "recommendation",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["Is 3:1 LTV to CAC a safe acquisition spend limit?"],
                    "concepts": ["ltv", "cac payback"],
                    "applicability": {"stage": ["pre-pmf", "growth"], "customer": [], "motion": [], "funding": []},
                    "implements_insights": [],
                    "implemented_by_tactics": [],
                },
                {
                    "id": "syn_legacy_04-002",
                    "source_id": "syn_legacy_04",
                    "kind": "metric",
                    "status": "active",
                    "revision": 1,
                    "title": "Use CAC payback months over gross profit MRR",
                    "home": "metrics/unit-math",
                    "statement": "Cap acquisition spend using observable CAC payback months divided by gross profit MRR.",
                    "nuance": "Measures observable cash recovery time rather than speculative lifetime.",
                    "boundary": "Longer payback requires verified multi-year enterprise retention or intentional brand capital.",
                    "mechanism": "Payback depends only on known CAC, price, and serving margin.",
                    "operator_test": "Compute CAC / (MRR * gross_margin).",
                    "quote": q4b,
                    "evidence_spans": [_make_span(b4, q4b, 1, c4[1]["start_sec"], c4[1]["end_sec"], by_id["syn_legacy_04"]["url"])],
                    "evidence_type": "recommendation",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["What replaces LTV as an acquisition spend cap?"],
                    "concepts": ["cac payback", "ltv"],
                    "applicability": {"stage": [], "customer": [], "motion": [], "funding": []},
                    "implements_insights": ["syn_legacy_04-001"],
                    "implemented_by_tactics": [],
                },
                {
                    "id": "syn_legacy_04-003",
                    "source_id": "syn_legacy_04",
                    "kind": "definition",
                    "status": "active",
                    "revision": 1,
                    "title": "Churn-driven revenue ceiling (Max MRR)",
                    "home": "metrics/unit-math",
                    "statement": "Monthly revenue hits a growth ceiling where churn dollars equal monthly new MRR, unless NRR >= 100%.",
                    "nuance": "Upgrades and expansion offset cancellation.",
                    "boundary": "Ceiling ceases to bind via churn once net revenue retention reaches or exceeds 100%.",
                    "mechanism": "Churn scales with installed base while constant new MRR stays flat.",
                    "operator_test": "Compare monthly new MRR / churn rate against current MRR and measure NRR.",
                    "quote": q4c,
                    "evidence_spans": [_make_span(b4, q4c, 2, c4[2]["start_sec"], c4[2]["end_sec"], by_id["syn_legacy_04"]["url"])],
                    "evidence_type": "definition",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["New MRR is steady while churn dollars grow; where does growth stop?"],
                    "concepts": ["max mrr", "churn ceiling"],
                    "applicability": {"stage": ["growth"], "customer": [], "motion": [], "funding": []},
                    "implements_insights": [],
                    "implemented_by_tactics": [],
                },
                {
                    "id": "syn_legacy_04-004",
                    "source_id": "syn_legacy_04",
                    "kind": "diagnostic",
                    "status": "active",
                    "revision": 1,
                    "title": "Winning A/B tests with flat overall conversion indicate wrong segment",
                    "home": "experimentation/ab-testing",
                    "statement": "Repeated locally winning A/B tests with flat aggregate conversion signal wrong-segment traffic rather than broken page copy.",
                    "nuance": "Separates statistical winner illusions from ICP mismatch.",
                    "boundary": "Does not prohibit experimentation when visitor intent matches target buyers.",
                    "mechanism": "Local copy wins cannot convert non-buyers in your funnel.",
                    "operator_test": "Segment conversion lift by qualified ICP traffic vs broad traffic.",
                    "quote": q4d,
                    "evidence_spans": [_make_span(b4, q4d, 3, c4[3]["start_sec"], c4[3]["end_sec"], by_id["syn_legacy_04"]["url"])],
                    "evidence_type": "recommendation",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["Our A/B tests keep winning individually but overall conversion is flat"],
                    "concepts": ["ab testing", "segment mismatch"],
                    "applicability": {"stage": [], "customer": [], "motion": [], "funding": []},
                    "implements_insights": [],
                    "implemented_by_tactics": [],
                },
            ],
            "rejects": [],
        })

        # Retired ID resolution test
        write_jsonl_atomic(ws / "insights" / "retired.jsonl", [{
            "id": "syn_overlap_01-999",
            "source_id": "syn_overlap_01",
            "status": "superseded",
            "replaced_by": ["syn_overlap_01-001"],
            "reason": "Merged duplicate wording into canonical activation gate.",
            "original_statement": "Old superseded phrasing.",
            "retired_at_revision": "1.0.0-initial",
        }])

        # Typed relation + reconciliation + concepts + routes
        write_jsonl_atomic(ws / "insights" / "relations.jsonl", [
            {"from_id": "syn_overlap_01-001", "to_id": "syn_legacy_04-004", "relation": "contrasts", "reason": "Activation gate vs segment traffic mismatch in flat conversion", "origin": "curated"},
        ])
        write_jsonl_atomic(ws / "insights" / "patterns.jsonl", [])
        write_jsonl_atomic(ws / "insights" / "reconciliation.jsonl", [{
            "id": "rec-density-vs-global",
            "title": "Local geographic density vs global async APIs",
            "atom_ids": ["syn_qual_02-001", "syn_overlap_01-002"],
            "apparent_tension": "Geographic clustering seems universal until non-local network dynamics are checked.",
            "separating_condition": "Whether supply and demand require geographic proximity.",
            "resolution_status": "conditional_split",
            "discriminating_evidence": "Check whether buyers only match local suppliers.",
            "do_not_average": "Do not force city-by-city launches on global async APIs.",
        }])
        write_json_atomic(ws / "taxonomy" / "concepts.json", {
            "schema_version": "1.0.0",
            "concepts": [{
                "concept": "churn ceiling",
                "definition": "MRR plateau where churn dollars match new MRR.",
                "aliases": ["max mrr", "growth ceiling"],
                "symptom_phrases": ["new mrr is steady while churn dollars keep increasing"],
                "confused_with": [{"term": "ltv", "distinction": "Max MRR computes a steady-state ceiling, not lifetime gross profit."}],
                "primary_homes": ["metrics/unit-math"],
                "anchor_atom_ids": ["syn_legacy_04-003"],
            }],
        })
        write_json_atomic(ws / "analysis" / "routes.json", {
            "schema_version": "1.0.0",
            "symptom_routes": [{
                "id": "sym-churn-ceiling",
                "title": "Growth flat while churn dollars climb",
                "example_questions": ["Where does growth stop as churn dollars rise?"],
                "required_facts": ["Monthly new MRR", "Monthly churn rate", "NRR"],
                "first_read_ids": ["syn_legacy_04-003", "syn_legacy_04-001"],
                "homes": ["metrics/unit-math"],
                "playbook": None,
                "alternatives": ["Use payback months"],
                "related_routes": [],
            }],
            "task_routes": [{
                "id": "task-activation-gate",
                "title": "Onboarding and activation instrumentation",
                "example_questions": ["Should we optimize top-of-funnel clicks before activation?"],
                "required_facts": ["Activation event definition"],
                "first_read_ids": ["syn_overlap_01-001"],
                "homes": ["activation/first-value"],
                "playbook": None,
                "alternatives": [],
                "related_routes": [],
            }],
        })

    def test_full_pipeline_regressions_and_portability(self) -> None:
        ws = self._setup_synthetic_workspace()

        # Verify VTT cleanup kept deliberate repetition, HTML '&', and negation
        clean_1, _ = extract_clean_body(ws / "corpus" / "transcripts" / "syn_overlap_01.md")
        self.assertIn("PMF & CAC.", clean_1)
        self.assertIn("Do not optimize clicks before activation.", clean_1)
        self.assertIn("measure payback months before scaling paid ads, measure payback months before scaling paid ads.", clean_1)

        # Negative test: broken quote fails validate_workspace
        bad_q = read_json(FIXTURES_DIR / "broken_extracts" / "bad_quote.json")
        cat = read_json(ws / "corpus" / "catalog.json")
        s1 = [s for s in cat["sources"] if s["id"] == "syn_overlap_01"][0]
        bad_q["clean_sha256"] = s1["clean_sha256"]
        write_json_atomic(ws / "insights" / "extracts" / "syn_overlap_01.json", bad_q)
        with self.assertRaises(SystemExit):
            validate_workspace(self.slug, scope="source")

        # Negative test: swapped timestamps fail validate_workspace
        (ws / "insights" / "extracts" / "syn_overlap_01.json").unlink()
        bad_ts = read_json(FIXTURES_DIR / "broken_extracts" / "swapped_timestamps.json")
        s2 = [s for s in cat["sources"] if s["id"] == "syn_qual_02"][0]
        bad_ts["clean_sha256"] = s2["clean_sha256"]
        write_json_atomic(ws / "insights" / "extracts" / "syn_qual_02.json", bad_ts)
        with self.assertRaises(SystemExit):
            validate_workspace(self.slug, scope="source")
        (ws / "insights" / "extracts" / "syn_qual_02.json").unlink()

        # Populate full valid extracts + synthesis
        self._populate_valid_extracts_and_synthesis(ws)
        plan = prepare_batches(self.slug)
        self.assertEqual(plan["pending_count"], 0)
        self.assertEqual(plan["status"], "ready_for_compile")

        # Negative test: circular 'requires' fails library validation
        shutil.copy2(FIXTURES_DIR / "broken_extracts" / "circular_requires.jsonl", ws / "insights" / "relations.jsonl")
        with self.assertRaises(SystemExit):
            validate_workspace(self.slug, scope="library")

        # Restore valid relations, compile, scaffold, and verify
        write_jsonl_atomic(ws / "insights" / "relations.jsonl", [
            {"from_id": "syn_overlap_01-001", "to_id": "syn_legacy_04-004", "relation": "contrasts", "reason": "Activation gate vs segment mismatch", "origin": "curated"},
        ])
        man1 = compile_to_staged(self.slug)
        staged = self.build_dir / "staged"
        scaffold_docs(self.slug)
        verify_res = verify_library_dir(staged, update_manifest_status=True)
        self.assertEqual(verify_res["release_status"], "verified_complete")
        # Confirm README/00-START-HERE status sync and rule onboarding prompt/template hygiene
        staged_readme = (staged / "README.md").read_text(encoding="utf-8")
        staged_start = (staged / "00-START-HERE.md").read_text(encoding="utf-8")
        staged_rule_tpl = (staged / "cursor-rule" / f"{self.slug}.mdc.template").read_text(encoding="utf-8")
        self.assertIn("`verified_complete`", staged_readme)
        self.assertIn("`verified_complete`", staged_start)
        self.assertIn(f"cursor-rule/{self.slug}.mdc.template", staged_readme)
        self.assertIn("Enable This Library in Any Project (Agent-Agnostic First)", staged_readme)
        self.assertIn("alwaysApply: false", staged_rule_tpl)
        self.assertNotIn("Reference Library Reference Library", staged_start)
        self.assertNotIn("..", staged_rule_tpl.replace("../", ""))

        # Determinism test: recompile identical inputs -> identical build_revision
        man2 = compile_to_staged(self.slug)
        scaffold_docs(self.slug)
        self.assertEqual(man1["build_revision"], man2["build_revision"])
        verify_library_dir(staged, update_manifest_status=True)

        # CLI query tests (including punctuation, reverse edge, cross-home, retired ID, namespace mismatch, degraded JSONL)
        qscript = str(staged / "scripts" / "query_atoms.py")
        with tempfile.TemporaryDirectory(prefix="ext consumer ") as ext_dir:
            cwd = Path(ext_dir)
            # Reverse edge reg02: related(syn_legacy_04-001) surfaces syn_legacy_04-002
            res_rel = run_cmd(["python3", qscript, "related", "syn_legacy_04-001", "--json"], timeout_sec=15, cwd=cwd)
            self.assertEqual(res_rel.returncode, 0, res_rel.stderr)
            rel_json = json.loads(res_rel.stdout)
            self.assertTrue(any(l["from_id"] == "syn_legacy_04-002" for l in rel_json["incoming_links"]))

            # Punctuation-safe FTS5 search
            res_punct = run_cmd(["python3", qscript, "search", "LTV:CAC? (10-year)!", "--json"], timeout_sec=15, cwd=cwd)
            self.assertEqual(res_punct.returncode, 0, res_punct.stderr)
            self.assertGreaterEqual(len(json.loads(res_punct.stdout)["results"]), 1)

            # Retired ID & wrong namespace
            res_ret = run_cmd(["python3", qscript, "get", "syn_overlap_01-999", "--json"], timeout_sec=15, cwd=cwd)
            self.assertEqual(json.loads(res_ret.stdout)["results"][0]["replaced_by"], ["syn_overlap_01-001"])

            res_ns = run_cmd(["python3", qscript, "get", "other-lib:syn_overlap_01-001", "--json"], timeout_sec=15, cwd=cwd)
            self.assertIn("Namespace mismatch", " ".join(json.loads(res_ns.stdout)["warnings"]))

            # Home listing & distinct count verification (reg04)
            res_home = run_cmd(["python3", qscript, "home", "metrics/unit-math", "--json"], timeout_sec=15, cwd=cwd)
            self.assertEqual(json.loads(res_home.stdout)["total_in_home"], 3)
            readme_text = (staged / "taxonomy" / "metrics" / "README.md").read_text(encoding="utf-8")
            self.assertIn("3 distinct", readme_text)

            # Cross-home formula search (reg03)
            res_max = run_cmd(["python3", qscript, "search", "churn dollars equal new MRR", "--json"], timeout_sec=15, cwd=cwd)
            self.assertEqual(json.loads(res_max.stdout)["results"][0]["id"], "syn_legacy_04-003")

            # Evidence retrieval with surrounding cues
            res_ev = run_cmd(["python3", qscript, "evidence", "syn_qual_02-001", "--context-cues", "1", "--json"], timeout_sec=15, cwd=cwd)
            ev_json = json.loads(res_ev.stdout)["results"][0]
            self.assertEqual(len(ev_json["spans"]), 2)
            self.assertGreaterEqual(len(ev_json["spans"][0]["nearby_cues"]), 2)

            # Brief surfaces conflicts & neighbors
            res_br = run_cmd(["python3", qscript, "brief", "launch in one dense neighborhood or global API", "--json"], timeout_sec=15, cwd=cwd)
            br_json = json.loads(res_br.stdout)
            self.assertTrue(any(c["id"] == "rec-density-vs-global" for c in br_json["conflicts"]))

            # Evaluate_reference offline test
            syn_eval = cwd / "syn_eval.json"
            write_json_atomic(syn_eval, {
                "positive_candidates": [{
                    "id": "s01", "topic": "max-mrr", "question": "New MRR is steady while churn dollars keep increasing; where does growth stop?",
                    "editorial_status": "labeled", "accepted_atom_ids": ["syn_legacy_04-003"], "required_conflict_or_boundary_ids": [],
                }],
                "negative_controls": [{"id": "n01", "category": "out-of-scope", "question": "What payroll tax forms does Delaware require?", "expected_behavior": "no_false_match"}],
            })
            ev_rep = evaluate_library(self.slug, eval_file=syn_eval, target_dir=staged)
            self.assertEqual(ev_rep["hits_top5"], 1)

            # Simulated iCloud conflict placeholder check: verify detects it, publish purges & succeeds
            conflict_file = staged / "README 2.md"
            conflict_file.write_text("stale cloud conflict", encoding="utf-8")
            with self.assertRaises(SystemExit):
                verify_library_dir(staged, update_manifest_status=False)
            (staged / ".DS_Store").write_text("finder meta", encoding="utf-8")

            # Atomic publish & rollback test into temp dest root
            with tempfile.TemporaryDirectory(prefix="pub_root_") as pub_root_s:
                pub_root = Path(pub_root_s)
                live_dir = publish_staged(self.slug, dest_root=pub_root)
                self.assertTrue((live_dir / "manifest.json").exists())
                self.assertFalse(conflict_file.exists())
                self.assertFalse((live_dir / "README 2.md").exists())
                self.assertFalse((live_dir / ".DS_Store").exists())
                # Publish second time to create backup, then rollback
                publish_staged(self.slug, dest_root=pub_root)
                rollback_live(self.slug, dest_root=pub_root)
                self.assertTrue((live_dir / "manifest.json").exists())

                # Degraded JSONL fallback when atoms.db is absent
                (live_dir / "insights" / "atoms.db").unlink()
                res_deg = run_cmd(["python3", str(live_dir / "scripts" / "query_atoms.py"), "brief", "churn dollars equal new MRR", "--json"], timeout_sec=15, cwd=cwd)
                deg_json = json.loads(res_deg.stdout)
                self.assertEqual(deg_json["retrieval_mode"], "degraded_jsonl")
                self.assertTrue(any(r["id"] == "syn_legacy_04-003" for r in deg_json["results"]))


class TestMultiChannelPipeline(unittest.TestCase):
    slug = "multi-ch-test"

    def setUp(self) -> None:
        self.build_dir = BUILD_WORK_ROOT / self.slug
        safe_rmtree(self.build_dir)

    def tearDown(self) -> None:
        safe_rmtree(self.build_dir)

    def test_multi_channel_discovery_curation_and_conflict_attribution(self) -> None:
        # 1. Init with two channels in rolling_frozen mode to verify per-channel boundary stopping
        init_res = init_workspace(
            slug=self.slug,
            title="Multi Channel Design Test",
            domain_description="Interface design principles across multiple channels",
            adapter="youtube_channel",
            channels=[
                {"source_url": "https://www.youtube.com/@ChannelAlpha", "label": "Channel Alpha"},
                {"source_url": "https://www.youtube.com/@ChannelBeta", "label": "Channel Beta"},
            ],
            days=30,
            as_of="2026-12-20T12:00:00Z",
        )
        cfg = init_res["config"]
        self.assertIn("channels", cfg)
        self.assertNotIn("source_url", cfg)

        def fake_resolve(url: str, configured_id: str = "", configured_label: str = ""):
            if "ChannelAlpha" in url:
                return "UCALPHA0000000000000001", configured_label or "Channel Alpha"
            return "UCBETA00000000000000002", configured_label or "Channel Beta"

        def fake_rss(ch_id: str):
            return {}

        def fake_flat(ch_url: str, tab: str, max_items: int = 200):
            if "ChannelAlpha" in ch_url:
                return [
                    {"playlist_index": 1, "id": "alpha_old1", "duration_seconds": 600, "title": "Alpha Old 1", "tab": tab},
                    {"playlist_index": 2, "id": "alpha_old2", "duration_seconds": 600, "title": "Alpha Old 2", "tab": tab},
                    {"playlist_index": 3, "id": "alpha_old3", "duration_seconds": 600, "title": "Alpha Old 3", "tab": tab},
                ]
            return [
                {"playlist_index": 1, "id": "beta_new1", "duration_seconds": 480, "title": "Beta Spacing Guide", "tab": tab},
                {"playlist_index": 2, "id": "wrong_ch1", "duration_seconds": 300, "title": "Hijacked Upload", "tab": tab},
            ]

        def fake_meta(video_ids):
            table = {
                "alpha_old1": {"id": "alpha_old1", "channel_id": "UCALPHA0000000000000001", "upload_date": "2026-09-01", "upload_timestamp_utc": "2026-09-01T00:00:00Z", "duration_seconds": 600, "has_en_manual_meta": True, "has_en_auto_meta": False, "title": "Alpha Old 1"},
                "alpha_old2": {"id": "alpha_old2", "channel_id": "UCALPHA0000000000000001", "upload_date": "2026-08-01", "upload_timestamp_utc": "2026-08-01T00:00:00Z", "duration_seconds": 600, "has_en_manual_meta": True, "has_en_auto_meta": False, "title": "Alpha Old 2"},
                "alpha_old3": {"id": "alpha_old3", "channel_id": "UCALPHA0000000000000001", "upload_date": "2026-07-01", "upload_timestamp_utc": "2026-07-01T00:00:00Z", "duration_seconds": 600, "has_en_manual_meta": True, "has_en_auto_meta": False, "title": "Alpha Old 3"},
                "beta_new1": {"id": "beta_new1", "channel_id": "UCBETA00000000000000002", "upload_date": "2026-12-10", "upload_timestamp_utc": "2026-12-10T00:00:00Z", "duration_seconds": 480, "has_en_manual_meta": True, "has_en_auto_meta": False, "title": "Beta Spacing Guide"},
                "wrong_ch1": {"id": "wrong_ch1", "channel_id": "UCFOREIGN99999999999999", "upload_date": "2026-12-12", "upload_timestamp_utc": "2026-12-12T00:00:00Z", "duration_seconds": 300, "has_en_manual_meta": True, "has_en_auto_meta": False, "title": "Hijacked Upload"},
            }
            return {vid: table[vid] for vid in video_ids if vid in table}

        with patch("builder.discover_youtube.resolve_channel_meta", side_effect=fake_resolve), \
             patch("builder.discover_youtube.fetch_rss_dates", side_effect=fake_rss), \
             patch("builder.discover_youtube.flat_list_tab", side_effect=fake_flat), \
             patch("builder.discover_youtube.inspect_video_metadata", side_effect=fake_meta):
            cand_rep = list_channel_candidates(self.slug, max_scan=10)
            self.assertEqual(len(cand_rep["candidates"]), 5)
            cat_roll = discover_youtube_channel(self.slug, max_scan=10, boundary_buffer=2)

        # Channel Alpha hitting boundary_buffer=2 must NOT stop Channel Beta from being discovered
        self.assertEqual([s["id"] for s in cat_roll["sources"]], ["beta_new1"])
        self.assertEqual(cat_roll["sources"][0]["channel_label"], "Channel Beta")
        self.assertTrue(any(e["id"] == "wrong_ch1" and "channel_mismatch" in e["reason"] for e in cat_roll["excluded"]))

        # 2. Re-init in curated multi-channel mode (per-channel expected IDs)
        init_workspace(
            slug=self.slug,
            title="Multi Channel Design Test",
            domain_description="Interface design principles across multiple channels",
            adapter="youtube_channel",
            channels=[
                {"source_url": "https://www.youtube.com/@ChannelAlpha", "label": "Channel Alpha", "expected_source_ids": ["alpha_old1", "wrong_ch1"]},
                {"source_url": "https://www.youtube.com/@ChannelBeta", "label": "Channel Beta", "expected_source_ids": ["beta_new1"]},
            ],
            update=True,
        )
        with patch("builder.discover_youtube.resolve_channel_meta", side_effect=fake_resolve), \
             patch("builder.discover_youtube.fetch_rss_dates", side_effect=fake_rss), \
             patch("builder.discover_youtube.inspect_video_metadata", side_effect=fake_meta):
            cat_cur = discover_youtube_channel(self.slug)

        self.assertEqual({s["id"] for s in cat_cur["sources"]}, {"alpha_old1", "beta_new1"})
        self.assertTrue(any(e["id"] == "wrong_ch1" and "channel_mismatch" in e["reason"] for e in cat_cur["excluded"]))
        rec_md = (self.build_dir / "workspace" / "corpus" / "source-reconciliation.md").read_text(encoding="utf-8")
        self.assertIn("Channel Alpha", rec_md)
        self.assertIn("Channel Beta", rec_md)

        # 3. Compile conflicting atoms from two channels & verify channel filtering + reconciliation participants
        ws = self.build_dir / "workspace"
        raw_dst = ws / "corpus" / "transcripts" / "raw"
        vtt_src = (SYN_FIXTURE / "raw_vtt" / "syn_overlap_01.en.vtt").read_text(encoding="utf-8")
        (raw_dst / "alpha_old1.en.vtt").write_text(vtt_src, encoding="utf-8")
        (raw_dst / "beta_new1.en.vtt").write_text(vtt_src, encoding="utf-8")
        cfg_path = self.build_dir / "config" / "framework.json"
        cfg_cur = read_json(cfg_path)
        cfg_cur["adapter"] = "local_transcripts"
        write_json_atomic(cfg_path, cfg_cur)
        fetch_all_transcripts(self.slug)

        cat = read_json(ws / "corpus" / "catalog.json")
        by_id = {s["id"]: s for s in cat["sources"]}
        q = "Do not optimize clicks before activation."
        for sid, aid, ch_stmt, title in [
            ("alpha_old1", "alpha_old1-001", "Use dense 4px table rows in power-user analytical dashboards.", "Dense table rows for analysts"),
            ("beta_new1", "beta_new1-001", "Use generous 16px row padding in self-serve onboarding dashboards.", "Generous row padding for new users"),
        ]:
            body, _ = extract_clean_body(ws / by_id[sid]["local_path"])
            cues = read_json(ws / by_id[sid]["cues_path"])["cues"]
            write_json_atomic(ws / "insights" / "extracts" / f"{sid}.json", {
                "schema_version": "1.0.0",
                "source_id": sid,
                "source_url": by_id[sid]["url"],
                "source_date": by_id[sid]["date"],
                "source_title": by_id[sid]["title"],
                "word_count": by_id[sid]["word_count"],
                "clean_sha256": by_id[sid]["clean_sha256"],
                "prompt_version": "1.0.0",
                "second_pass": True,
                "review_status": "reviewed",
                "extraction_note": "Pass 2 verified synthetic multi-channel extract for conflict attribution test.",
                "section_coverage": [{"section": "full", "cue_start": 0, "cue_end": len(cues) - 1, "disposition": "covered", "covered_atom_ids": [aid]}],
                "atoms": [{
                    "id": aid,
                    "source_id": sid,
                    "kind": "tactic",
                    "status": "active",
                    "revision": 1,
                    "title": title,
                    "home": "layout/table-density",
                    "statement": ch_stmt,
                    "nuance": "Cross-channel design test atom.",
                    "boundary": "Depends on user expertise and dashboard task.",
                    "mechanism": "Visual density trades scannable throughput against cognitive load.",
                    "operator_test": "Check whether users scan hundreds of rows daily or onboard once.",
                    "quote": q,
                    "evidence_spans": [_make_span(body, q, 2, cues[2]["start_sec"], cues[2]["end_sec"], by_id[sid]["url"])],
                    "evidence_type": "recommendation",
                    "speaker": "Host",
                    "speaker_role": "host",
                    "caption_type": "synthetic",
                    "question_phrases": ["What dashboard table row density should we use?"],
                    "concepts": ["table density", "dashboard spacing"],
                    "applicability": {},
                    "implements_insights": [],
                    "implemented_by_tactics": [],
                }],
                "rejects": [],
            })

        write_jsonl_atomic(ws / "insights" / "relations.jsonl", [
            {"from_id": "alpha_old1-001", "to_id": "beta_new1-001", "relation": "contrasts", "reason": "Compact power-user rows vs spacious onboarding rows", "origin": "curated"},
        ])
        write_jsonl_atomic(ws / "insights" / "patterns.jsonl", [])
        write_jsonl_atomic(ws / "insights" / "reconciliation.jsonl", [{
            "id": "rec-table-density",
            "title": "Compact vs generous table row padding",
            "atom_ids": ["alpha_old1-001", "beta_new1-001"],
            "apparent_tension": "Alpha recommends 4px dense rows while Beta recommends 16px generous padding.",
            "separating_condition": "Expert daily analytical workflows vs first-time self-serve onboarding.",
            "resolution_status": "scope_split",
            "discriminating_evidence": "Measure rows scanned per session and task completion errors.",
            "do_not_average": "Do not split the difference to 10px without testing both audiences.",
        }])
        write_json_atomic(ws / "taxonomy" / "concepts.json", {
            "schema_version": "1.0.0",
            "concepts": [{
                "concept": "table density",
                "definition": "Vertical spacing inside data tables.",
                "aliases": ["row padding", "dashboard density"],
                "symptom_phrases": ["tables feel cramped or hard to scan"],
                "confused_with": [],
                "primary_homes": ["layout/table-density"],
                "anchor_atom_ids": ["alpha_old1-001", "beta_new1-001"],
            }],
        })
        write_json_atomic(ws / "analysis" / "routes.json", {
            "schema_version": "1.0.0",
            "symptom_routes": [],
            "task_routes": [{
                "id": "task-table-density",
                "title": "Choose dashboard table density",
                "example_questions": ["What dashboard table row padding should we use?"],
                "required_facts": ["User frequency and rows per viewport"],
                "first_read_ids": ["alpha_old1-001", "beta_new1-001"],
                "homes": ["layout/table-density"],
                "playbook": None,
                "alternatives": [],
                "related_routes": [],
            }],
        })

        compile_to_staged(self.slug)
        staged = self.build_dir / "staged"
        scaffold_docs(self.slug)
        verify_res = verify_library_dir(staged, update_manifest_status=True)
        self.assertEqual(verify_res["release_status"], "verified_complete")

        recon_md = (staged / "insights" / "reconciliation.md").read_text(encoding="utf-8")
        self.assertIn("`alpha_old1-001` (Channel Alpha)", recon_md)
        self.assertIn("`beta_new1-001` (Channel Beta)", recon_md)
        self.assertIn("Channels involved:** Channel Alpha vs Channel Beta", recon_md)

        readme = (staged / "README.md").read_text(encoding="utf-8")
        self.assertIn("## Source Channels", readme)
        self.assertIn("Channel Alpha", readme)
        self.assertIn("Channel Beta", readme)

        qscript = str(staged / "scripts" / "query_atoms.py")
        res_ch = run_cmd(["python3", qscript, "search", "table density", "--channel", "Channel Beta", "--json"], timeout_sec=15)
        self.assertEqual(res_ch.returncode, 0, res_ch.stderr)
        ch_hits = json.loads(res_ch.stdout)["results"]
        self.assertEqual([h["id"] for h in ch_hits], ["beta_new1-001"])
        self.assertEqual(ch_hits[0]["evidence_locator"]["channel_label"], "Channel Beta")

        res_br = run_cmd(["python3", qscript, "brief", "dashboard table row density", "--json"], timeout_sec=15)
        self.assertEqual(res_br.returncode, 0, res_br.stderr)
        conflicts = json.loads(res_br.stdout)["conflicts"]
        self.assertEqual(len(conflicts), 1)
        part_labels = {p["channel_label"] for p in conflicts[0]["participants"]}
        self.assertEqual(part_labels, {"Channel Alpha", "Channel Beta"})


if __name__ == "__main__":
    unittest.main()
