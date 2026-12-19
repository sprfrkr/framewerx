"""
Stage 9b: Repeatable retrieval, baseline comparison, negative-control,
and regression evaluator.

Keeps deterministic measurements strictly separate from editorial reviews.
Scores top-5 distinct active atom IDs returned by scripts/query_atoms.py brief
against independently labeled ground-truth IDs and reports failure causes.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import get_build_paths, log, read_json, read_jsonl, run_cmd, write_json_atomic


def _plain_keyword_baseline(atoms: List[Dict[str, Any]], query: str, limit: int = 5) -> List[str]:
    """Simple unassisted lexical overlap baseline on the same corpus for comparison."""
    tokens = {t for t in re.findall(r"[a-zA-Z0-9]+", query.lower()) if len(t) >= 3}
    scored = []
    for a in atoms:
        if a.get("status") != "active":
            continue
        txt = f"{a.get('title', '')} {a.get('statement', '')} {a.get('quote', '')}".lower()
        hits = sum(1 for t in tokens if t in txt)
        if hits > 0:
            scored.append((-hits, a["id"]))
    scored.sort()
    return [aid for _, aid in scored[:limit]]


def evaluate_library(
    slug: str,
    eval_file: Path,
    target_dir: Optional[Path] = None,
    blind_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run deterministic retrieval & boundary checks and emit an itemized evaluation report."""
    paths = get_build_paths(slug)
    lib_dir = target_dir or paths["staged"]
    qscript = str(lib_dir / "scripts" / "query_atoms.py")
    eval_doc = read_json(eval_file)
    atoms = read_jsonl(lib_dir / "insights" / "atoms.jsonl")

    positives = eval_doc.get("positive_candidates", [])
    labeled = [q for q in positives if q.get("editorial_status") == "labeled" and q.get("accepted_atom_ids")]
    unlabeled = [q["id"] for q in positives if q not in labeled]

    log("evaluate", f"Evaluating {lib_dir}: {len(labeled)} labeled positive queries ({len(unlabeled)} unlabeled), {len(eval_doc.get('negative_controls', []))} negative controls")

    pos_results: List[Dict[str, Any]] = []
    hits_top5 = 0
    baseline_hits_top5 = 0

    with tempfile.TemporaryDirectory(prefix="eval_cwd_") as tmpdir:
        cwd = Path(tmpdir)
        for q in labeled:
            res = run_cmd(["python3", qscript, "brief", q["question"], "--limit", "5", "--explain", "--json"], timeout_sec=15, cwd=cwd)
            if res.returncode != 0:
                raise SystemExit(f"[evaluate] query_atoms.py failed on {q['id']}: {res.stderr}")
            data = json.loads(res.stdout)
            returned_ids = [r["id"] for r in data.get("results", [])]
            neighbor_ids = [n["id"] for n in data.get("supporting_and_limiting_neighbors", [])]
            conflict_atom_ids = {aid for c in data.get("conflicts", []) for aid in c.get("atom_ids", [])}

            accepted = set(q["accepted_atom_ids"])
            first_rank = next((idx + 1 for idx, aid in enumerate(returned_ids) if aid in accepted), None)
            hit = first_rank is not None
            if hit:
                hits_top5 += 1

            base_ids = _plain_keyword_baseline(atoms, q["question"], limit=5)
            base_hit = any(aid in accepted for aid in base_ids)
            if base_hit:
                baseline_hits_top5 += 1

            req_conflicts = set(q.get("required_conflict_or_boundary_ids", []))
            surfaced_pool = set(returned_ids) | set(neighbor_ids) | conflict_atom_ids
            missing_boundaries = sorted(req_conflicts - surfaced_pool)

            pos_results.append({
                "id": q["id"],
                "topic": q["topic"],
                "hit_top5": hit,
                "first_rank": first_rank,
                "baseline_hit_top5": base_hit,
                "returned_top5": returned_ids,
                "missing_required_boundaries": missing_boundaries,
            })

        # Evaluate negative controls
        neg_results: List[Dict[str, Any]] = []
        for neg in eval_doc.get("negative_controls", []):
            res = run_cmd(["python3", qscript, "brief", neg["question"], "--limit", "5", "--json"], timeout_sec=15, cwd=cwd)
            data = json.loads(res.stdout) if res.returncode == 0 else {"error": res.stderr}
            neg_results.append({
                "id": neg["id"],
                "category": neg["category"],
                "returned_ids": [r["id"] for r in data.get("results", [])],
                "warnings": data.get("warnings", []),
                "expected_behavior": neg["expected_behavior"],
            })

        # Evaluate blind paraphrases if populated
        blind_results: List[Dict[str, Any]] = []
        if blind_file and blind_file.exists():
            bdoc = read_json(blind_file)
            for bp in bdoc.get("paraphrases", []):
                if not bp.get("accepted_atom_ids"):
                    continue
                res = run_cmd(["python3", qscript, "brief", bp["question"], "--limit", "5", "--json"], timeout_sec=15, cwd=cwd)
                data = json.loads(res.stdout)
                ret = [r["id"] for r in data.get("results", [])]
                acc = set(bp["accepted_atom_ids"])
                blind_results.append({
                    "id": bp["id"],
                    "hit_top5": any(a in acc for a in ret),
                    "returned_top5": ret,
                })

    denom = len(labeled)
    hit_rate = round(hits_top5 / denom, 4) if denom else 0.0
    base_rate = round(baseline_hits_top5 / denom, 4) if denom else 0.0
    blind_hits = sum(1 for b in blind_results if b["hit_top5"])

    report = {
        "slug": slug,
        "target": str(lib_dir),
        "positive_scored": denom,
        "positive_unlabeled": len(unlabeled),
        "hits_top5": hits_top5,
        "hit_rate_top5": hit_rate,
        "baseline_hits_top5": baseline_hits_top5,
        "baseline_hit_rate_top5": base_rate,
        "blind_scored": len(blind_results),
        "blind_hits_top5": blind_hits,
        "positive_details": pos_results,
        "negative_controls": neg_results,
        "blind_details": blind_results,
    }
    out_path = paths["reports"] / "evaluation.json"
    write_json_atomic(out_path, report)
    log(
        "evaluate",
        f"Score: {hits_top5}/{denom} ({hit_rate:.1%}) vs baseline {baseline_hits_top5}/{denom} ({base_rate:.1%}); blind={blind_hits}/{len(blind_results)}. Report: {out_path}",
    )
    return report


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Evaluate retrieval relevance & boundary safety")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--eval-file", required=True)
    parser.add_argument("--blind-file", default=None)
    parser.add_argument("--target-dir", default=None)
    args = parser.parse_args(argv)
    evaluate_library(
        args.slug,
        eval_file=Path(args.eval_file),
        target_dir=Path(args.target_dir) if args.target_dir else None,
        blind_file=Path(args.blind_file) if args.blind_file else None,
    )


if __name__ == "__main__":
    main()
