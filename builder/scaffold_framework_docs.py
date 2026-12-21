"""
Stage 8b: Consumer documentation & agent adapter scaffolder.

Renders parameterized agent-agnostic templates (`AGENTS.md`, `00-START-HERE.md`,
`README.md`, `Insights.md`) plus optional editor/agent adapters (`CLAUDE.md`,
`.cursor/rules/<slug>.mdc`, `cursor-rule/<slug>.mdc.template`) while preserving
any hand-curated text outside <!-- GENERATED:START --> ... <!-- GENERATED:END --> blocks
on existing files. Never overwrites curated caveats unless --force-all is passed.
"""

from __future__ import annotations

import argparse
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import (
    TEMPLATES_DIR,
    get_build_paths,
    log,
    purge_icloud_conflicts,
    read_json,
    read_jsonl,
    resolve_publish_root,
    write_text_atomic,
)

GEN_BLOCK_RE = re.compile(r"<!-- GENERATED:START -->.*?<!-- GENERATED:END -->", re.DOTALL)


def _strip_trailing_period(text: str) -> str:
    """Normalize descriptive fragments so template periods never produce '..'."""
    return text.strip().rstrip(".")


def _lower_first_if_prose(text: str, title: str = "") -> str:
    """Lowercase the leading word when embedding prose mid-sentence, keeping proper nouns/acronyms intact."""
    s = _strip_trailing_period(text)
    if len(s) >= 2 and s[0].isupper() and s[1].islower():
        first_word = s.split(" ", 1)[0]
        # Preserve proper nouns present in the library title or common tech brand names
        title_words = {w.strip(".,:;()[]{}") for w in title.split() if w and w[0].isupper()}
        if first_word in title_words or first_word in {"Google", "Apple", "Figma", "Adobe", "YouTube", "GitHub", "Python"}:
            return s
        return s[0].lower() + s[1:]
    return s


def _clean_rule_description(text: str, max_len: int = 240) -> str:
    """Trim rule frontmatter cleanly on a clause or word boundary without dangling conjunctions."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned.rstrip(".,;: ") + "."
    cut = cleaned[:max_len]
    # Prefer cutting at a comma/semicolon boundary past halfway so clauses remain grammatical
    last_clause = max(cut.rfind(", "), cut.rfind("; "))
    if last_clause >= max_len // 2:
        cut = cut[:last_clause]
    else:
        cut = cut.rsplit(" ", 1)[0]
    cut = re.sub(r"[\s,;:\-]+(and|or|with|for|of|to|on|in|by|before|after)$", "", cut, flags=re.IGNORECASE)
    return cut.rstrip(".,;: ") + "."


def _format_window_desc(win: Dict[str, Any], frozen_at: str) -> str:
    """Render human-readable snapshot window text instead of raw 'all [None .. None)'."""
    mode = win.get("mode") or "all"
    since = win.get("since_utc")
    until = win.get("until_utc")
    if mode == "all" and not since and not until:
        return f"all (curated snapshot, frozen {frozen_at})"
    return f"{mode} [{since} .. {until})"


def _header_title(title: str) -> str:
    """Avoid appending 'Reference Library' when the library title already ends with it."""
    t = title.strip()
    if t.lower().endswith("reference library"):
        return t
    return f"{t} Reference Library"


def _replace_generated_block(existing_text: str, rendered_text: str) -> str:
    """Replace only the <!-- GENERATED:START -->...<!-- GENERATED:END --> region if present."""
    new_block = GEN_BLOCK_RE.search(rendered_text)
    if new_block and GEN_BLOCK_RE.search(existing_text):
        return GEN_BLOCK_RE.sub(new_block.group(0), existing_text, count=1)
    return existing_text


def _render_tpl(tpl_name: str, subs: Dict[str, str]) -> str:
    """Substitute {{KEY}} placeholders from a template file."""
    raw = (TEMPLATES_DIR / tpl_name).read_text(encoding="utf-8")
    for k, v in subs.items():
        raw = raw.replace(f"{{{{{k}}}}}", str(v))
    return raw


def scaffold_docs(
    slug: str,
    target_dir: Optional[Path] = None,
    dest_root: Optional[Path] = None,
    when_to_use: str = "",
    domain_scope_summary: str = "",
    curated_caveats: str = "",
    force_all: bool = False,
) -> Path:
    """Render agent-agnostic consumer docs and optional adapters inside staged directory (or custom target_dir)."""
    paths = get_build_paths(slug)
    resolved_dest = resolve_publish_root(dest_root)
    root = target_dir or paths["staged"]
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"[error] Missing {manifest_path}. Run compile first.")
    manifest = read_json(manifest_path)
    # Fall back to manifest fields when scaffolding an isolated target without .build/<slug>/config/
    cfg = read_json(paths["config"]) if paths["config"].exists() else {
        "title": manifest.get("title", slug.upper()),
        "domain_description": manifest.get("domain_description", ""),
        "window": manifest.get("snapshot_window", {}),
    }
    counts = manifest["counts"]

    atoms = read_jsonl(root / "insights" / "atoms.jsonl")
    by_kind: Dict[str, int] = defaultdict(int)
    by_home: Dict[str, int] = defaultdict(int)
    for a in atoms:
        if a.get("status") == "active":
            by_kind[a["kind"]] += 1
            by_home[a["home"]] += 1

    breakdown_lines = [
        "| Kind | Distinct Active Atoms |",
        "|---|---:|",
    ]
    for k, v in sorted(by_kind.items()):
        breakdown_lines.append(f"| `{k}` | {v} |")
    breakdown_lines.extend(["", "| Primary Home | Distinct Active Atoms |", "|---|---:|"])
    for h, v in sorted(by_home.items()):
        breakdown_lines.append(f"| `{h}` | {v} |")

    win = cfg.get("window") or manifest.get("snapshot_window") or {}
    frozen_at = win.get("as_of_utc", manifest["compiled_at_utc"])
    window_desc = _format_window_desc(win, frozen_at)
    final_lib_path = str(resolved_dest / (cfg.get("publish_dir_name") or slug))
    title = cfg["title"]
    raw_scope = domain_scope_summary or cfg["domain_description"]
    scope_fragment = _lower_first_if_prose(raw_scope, title=title)
    header_title = _header_title(title)
    short_description = _clean_rule_description(
        f"Consult the {title} ({slug}) reference library for {scope_fragment}",
        max_len=240,
    )
    default_when = when_to_use or (
        f"Use this library when asking about, designing, diagnosing, reviewing, or auditing {scope_fragment}. "
        f"Cite `{slug}:<atom-id>` in every recommendation."
    )
    default_caveats = curated_caveats or (
        "- **Source provenance:** Verify whether each atom's caption track is `manual` or `auto` via `scripts/query_atoms.py evidence <id>`.\n"
        "- **Snapshot boundary:** Only items inside the frozen window in `manifest.json` are included; see `corpus/source-reconciliation.md`."
    )

    # Derive a domain-authentic smoke-test query from concepts.json rather than hardcoding a single domain term.
    sample_query = "framework"
    concepts_path = root / "taxonomy" / "concepts.json"
    if concepts_path.exists():
        try:
            c_data = read_json(concepts_path)
            c_list = c_data.get("concepts", []) if isinstance(c_data, dict) else []
            if c_list and isinstance(c_list[0], dict):
                raw_label = str(
                    c_list[0].get("concept")
                    or c_list[0].get("label")
                    or c_list[0].get("id")
                    or ""
                ).strip()
                if raw_label:
                    sample_query = raw_label.replace("-", " ")
        except Exception:
            pass

    has_visuals = counts.get("visual_anchors_total", 0) > 0 or counts.get("atoms_visual_required", 0) > 0
    visual_stats_rows = ""
    visual_storage_note = ""
    visual_evidence_section = ""
    visual_fast_step = ""
    visual_limit_bullet = ""
    if has_visuals:
        visual_stats_rows = (
            f"\n| Atoms requiring visual evidence | {counts.get('atoms_visual_required', 0)} |"
            f"\n| Verified visual anchors | {counts.get('visual_anchors_total', 0)} |"
        )
        visual_storage_note = " + verified JPEG visual keyframes under `corpus/visuals/`"
        visual_evidence_section = (
            "\n## Visual Evidence Verification\n"
            "This library pairs transcript claims with verified on-screen JPEG evidence under `corpus/visuals/<source_id>/`.\n"
            "- Whenever a returned atom reports `\"visual_dependency\": \"required\"`, open the cited `asset_path` image before giving a high-confidence recommendation (especially for diagrams, before/after comparisons, unspoken matrices, and software UI panels).\n"
            "- Treat `\"visual_dependency\": \"helpful\"` anchors as optional confirmation and `\"none\"` as self-contained text.\n"
        )
        visual_fast_step = (
            "   - For any atom with `\"visual_dependency\": \"required\"`, inspect its cited JPEG `asset_path` under `corpus/visuals/` before making visual claims.\n"
        )
        visual_limit_bullet = (
            "- Do not describe what a `visual_dependency: \"required\"` diagram or before/after screenshot shows without inspecting its cited `asset_path`.\n"
        )

    # Build optional multi-channel roster section inside generated blocks when >1 channel exists
    channels_list: List[Dict[str, Any]] = list(manifest.get("channels") or [])
    if not channels_list and (root / "corpus" / "catalog.json").exists():
        try:
            channels_list = list(read_json(root / "corpus" / "catalog.json").get("channels") or [])
        except Exception:
            channels_list = []
    channels_section = ""
    if len(channels_list) > 1:
        ch_rows = [
            "\n## Source Channels",
            "| Channel | Canonical ID | Included Videos |",
            "|---|---|---:|",
        ]
        for ch in channels_list:
            lbl = str(ch.get("label") or ch.get("source_url") or ch.get("channel_id")).replace("|", "/")
            ch_rows.append(f"| {lbl} | `{ch.get('channel_id', '')}` | {ch.get('included_count', 0)} |")
        ch_rows.append("")
        ch_rows.append(
            "Filter searches to a single channel with `--channel \"<label-or-id>\"`. "
            "Conflicting guidance across channels is split rather than averaged in `insights/reconciliation.md`."
        )
        channels_section = "\n".join(ch_rows) + "\n"

    subs = {
        "SLUG": slug,
        "TITLE": title,
        "HEADER_TITLE": header_title,
        "DOMAIN_DESCRIPTION": cfg["domain_description"],
        "SAMPLE_QUERY": sample_query,
        "CHANNELS_SECTION": channels_section,
        "VISUAL_STATS_ROWS": visual_stats_rows,
        "VISUAL_STORAGE_NOTE": visual_storage_note,
        "VISUAL_EVIDENCE_SECTION": visual_evidence_section,
        "VISUAL_FAST_STEP": visual_fast_step,
        "VISUAL_LIMIT_BULLET": visual_limit_bullet,
        "BUILD_REVISION": manifest["build_revision"],
        "RELEASE_STATUS": manifest["release_status"],
        "SNAPSHOT_SUMMARY": window_desc,
        "WINDOW_DESC": window_desc,
        "FROZEN_AT_UTC": frozen_at,
        "ROOT_OR_REL": final_lib_path,
        "DEFAULT_LIBRARY_PATH": final_lib_path,
        "SHORT_DESCRIPTION": short_description,
        "DOMAIN_SCOPE_SUMMARY": scope_fragment,
        "DOMAIN_SCOPE_FRAGMENT": scope_fragment,
        "WHEN_TO_USE": default_when,
        "CURATED_CAVEATS": default_caveats,
        "BREAKDOWN_MARKDOWN": "\n".join(breakdown_lines),
        "SOURCES_DISCOVERED": str(counts["sources_discovered"]),
        "SOURCES_ELIGIBLE": str(counts["sources_eligible"]),
        "SOURCES_FETCHED": str(counts["sources_fetched"]),
        "SOURCES_PARTIAL": str(counts["sources_partial"]),
        "SOURCES_GAP": str(counts["sources_gap"]),
        "SOURCES_EXTRACTED": str(counts["sources_extracted"]),
        "SOURCES_REVIEWED": str(counts["sources_reviewed"]),
        "SOURCES_PUBLISHED": str(counts["sources_published"]),
        "ATOMS_ACTIVE": str(counts["atoms_active"]),
        "ATOMS_RETIRED": str(counts["atoms_retired"]),
        "REJECTS": str(counts["rejects"]),
        "RELATIONS": str(counts["relations"]),
        "PATTERNS": str(counts["patterns"]),
        "RECONCILIATIONS": str(counts["reconciliations"]),
        "ROUTES": str(counts["routes"]),
        "PLAYBOOKS": str(counts["playbooks"]),
    }

    mappings = [
        ("00-START-HERE.md.tpl", root / "00-START-HERE.md", True),
        ("README.md.tpl", root / "README.md", True),
        ("AGENTS.md.tpl", root / "AGENTS.md", False),
        ("CLAUDE.md.tpl", root / "CLAUDE.md", False),
        ("Insights.md.tpl", root / "Insights.md", True),
        ("workspace-rule.mdc.tpl", root / ".cursor" / "rules" / f"{slug}.mdc", False),
        ("scoped-rule.mdc.template.tpl", root / "cursor-rule" / f"{slug}.mdc.template", False),
        ("HOW-TO-RUN.md.tpl", root / "analysis" / "HOW-TO-RUN.md", False),
        ("intake.md.tpl", root / "analysis" / "intake.md", False),
        ("output-template.md.tpl", root / "analysis" / "output-template.md", False),
    ]

    for tpl_name, dst_path, has_generated_block in mappings:
        rendered = _render_tpl(tpl_name, subs)
        if dst_path.exists() and not force_all:
            if has_generated_block:
                updated = _replace_generated_block(dst_path.read_text(encoding="utf-8"), rendered)
                write_text_atomic(dst_path, updated)
            # Otherwise preserve existing curated file intact
            continue
        write_text_atomic(dst_path, rendered)

    # Ensure standalone query_atoms.py is present & executable
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    q_dst = root / "scripts" / "query_atoms.py"
    shutil.copy2(TEMPLATES_DIR / "query_atoms.py", q_dst)
    q_dst.chmod(0o755)

    # Strip any iCloud conflict placeholders materialized during doc scaffolding
    purge_icloud_conflicts(root)

    log("scaffold", f"Scaffolded consumer docs & rules in {root}")
    return root


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Scaffold consumer docs and agent adapters into staged library")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--target-dir", default=None)
    parser.add_argument("--dest-root", default=None)
    parser.add_argument("--force-all", action="store_true")
    args = parser.parse_args(argv)
    scaffold_docs(
        args.slug,
        target_dir=Path(args.target_dir) if args.target_dir else None,
        dest_root=Path(args.dest_root) if args.dest_root else None,
        force_all=args.force_all,
    )


if __name__ == "__main__":
    main()
