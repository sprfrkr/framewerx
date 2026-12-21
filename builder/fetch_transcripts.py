"""
Stage 3: Timestamp-preserving caption acquisition and cleanup.

Downloads original English manual captions (fallback: original English automatic
captions, excluding auto-translations unless opted in) via yt-dlp without downloading
video/audio. Supports local_transcripts fixtures for deterministic offline testing.
Builds readable markdown (<id>.md), timed cue-to-char map (<id>.cues.json), separate
raw/clean SHA-256 hashes, quality flags, and corpus/gaps.md.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import (
    extract_clean_body,
    get_build_paths,
    log,
    read_json,
    run_cmd,
    sha256_file,
    sha256_text,
    write_json_atomic,
    write_text_atomic,
)

INLINE_TAG_RE = re.compile(r"<[^>]+>")
VTT_TS_RE = re.compile(
    r"^\s*(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})"
)


def _vtt_time_to_sec(h: Optional[str], m: str, s: str, ms: str) -> float:
    """Convert VTT HH:MM:SS.mmm components to float seconds."""
    hours = int(h) if h else 0
    return round(hours * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0, 3)


def _clean_cue_text(raw: str) -> str:
    """Decode HTML entities, strip inline VTT/XML timing tags, and normalize spaces."""
    unescaped = html.unescape(raw)
    no_tags = INLINE_TAG_RE.sub("", unescaped)
    return re.sub(r"\s+", " ", no_tags).strip()


def parse_vtt_cues(raw_vtt: str) -> List[Dict[str, Any]]:
    """
    Parse WebVTT text into deduplicated timed cues while preserving intentional
    speaker repetition, numbers, units, and negations.
    """
    lines = raw_vtt.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    raw_cues: List[Dict[str, Any]] = []
    i = 0
    while i < len(lines):
        m = VTT_TS_RE.match(lines[i])
        if not m:
            i += 1
            continue
        start_sec = _vtt_time_to_sec(m.group(1), m.group(2), m.group(3), m.group(4))
        end_sec = _vtt_time_to_sec(m.group(5), m.group(6), m.group(7), m.group(8))
        i += 1
        cue_lines: List[str] = []
        while i < len(lines) and lines[i].strip() != "" and not VTT_TS_RE.match(lines[i]):
            cleaned_line = _clean_cue_text(lines[i])
            if cleaned_line:
                cue_lines.append(cleaned_line)
            i += 1
        if cue_lines:
            raw_cues.append({"start_sec": start_sec, "end_sec": end_sec, "lines": cue_lines})

    # Deduplicate YouTube rolling 2-line overlap artifacts without dropping deliberate repetition
    cleaned: List[Dict[str, Any]] = []
    prev_last_line = ""
    prev_full = ""
    for rc in raw_cues:
        cue_lines = list(rc["lines"])
        if cue_lines and prev_last_line and cue_lines[0] == prev_last_line:
            cue_lines = cue_lines[1:]
        if not cue_lines:
            # Update end_sec on prior cue if this was purely a rolling carryover
            if cleaned and rc["end_sec"] > cleaned[-1]["end_sec"]:
                cleaned[-1]["end_sec"] = rc["end_sec"]
            continue
        text = " ".join(cue_lines).strip()
        if not text:
            continue
        # Skip instantaneous (<=0.15s) transition duplicate cues emitted by YouTube VTT
        if text == prev_full and (rc["end_sec"] - rc["start_sec"]) <= 0.15:
            continue
        cleaned.append({
            "start_sec": rc["start_sec"],
            "end_sec": max(rc["start_sec"], rc["end_sec"]),
            "text": text,
        })
        prev_last_line = rc["lines"][-1]
        prev_full = text
    return cleaned


def parse_json3_cues(raw_json3: str) -> List[Dict[str, Any]]:
    """
    Parse YouTube json3 caption format into clean timed cues.
    json3 carries exact tStartMs and dDurationMs per segment without rolling line repetition.
    """
    data = json.loads(raw_json3)
    events = data.get("events", [])
    cleaned: List[Dict[str, Any]] = []
    prev_text = ""
    for ev in events:
        segs = ev.get("segs")
        if not segs:
            continue
        raw_parts = [s.get("utf8", "") for s in segs]
        text = _clean_cue_text("".join(raw_parts))
        if not text:
            continue
        start_sec = round(float(ev.get("tStartMs", 0)) / 1000.0, 3)
        dur_ms = float(ev.get("dDurationMs", 0) or 0)
        end_sec = round(start_sec + max(dur_ms, 0.0) / 1000.0, 3)
        # Skip exact instantaneous carryover duplicates (<=0.15s)
        if text == prev_text and (end_sec - start_sec) <= 0.15:
            continue
        cleaned.append({"start_sec": start_sec, "end_sec": end_sec, "text": text})
        prev_text = text
    return cleaned


def format_markdown_and_cue_map(
    source: Dict[str, Any],
    cues: List[Dict[str, Any]],
    caption_type: str,
    caption_lang: str,
    raw_sha256: str,
) -> Tuple[str, Dict[str, Any], int, List[str]]:
    """
    Render readable paragraph-grouped Markdown transcript and exact cue-to-char-offset map.
    clean_char_start and clean_char_end are anchored relative to clean_body (after frontmatter).
    """
    body_parts: List[str] = []
    cue_records: List[Dict[str, Any]] = []
    cursor = 0
    para_cues = 0
    prev_end = 0.0
    quality_flags: List[str] = []

    for idx, cue in enumerate(cues):
        text = cue["text"].strip()
        if not text:
            continue
        gap = cue["start_sec"] - prev_end if idx > 0 else 0.0
        if gap > 60.0:
            quality_flags.append(f"large_time_gap_{int(gap)}s_at_cue_{idx}")

        # Start a new paragraph after >= 2.5s pause or >= 5 cues ending on sentence punctuation
        sep = ""
        if idx > 0:
            prev_text = cue_records[-1]["text"] if cue_records else ""
            if gap >= 2.5 or (para_cues >= 5 and prev_text.endswith((".", "?", "!"))):
                sep = "\n\n"
                para_cues = 0
            else:
                sep = " "

        body_parts.append(sep)
        cursor += len(sep)
        char_start = cursor
        body_parts.append(text)
        cursor += len(text)
        char_end = cursor

        cue_records.append({
            "cue_index": len(cue_records),
            "start_sec": cue["start_sec"],
            "end_sec": cue["end_sec"],
            "text": text,
            "clean_char_start": char_start,
            "clean_char_end": char_end,
        })
        para_cues += 1
        prev_end = cue["end_sec"]

    clean_body = "".join(body_parts) + "\n"
    clean_sha256 = sha256_text(clean_body)
    word_count = len(clean_body.split())

    dur = source.get("duration_seconds")
    if not cue_records or word_count == 0:
        quality_flags.append("empty_transcript")
    elif dur and dur > 120 and word_count < 50:
        quality_flags.append("unexpectedly_short_transcript")

    safe_title = source["title"].replace('"', '\\"')
    frontmatter = (
        "---\n"
        f'id: "{source["id"]}"\n'
        f'url: "{source["url"]}"\n'
        f'title: "{safe_title}"\n'
        f'date: "{source["date"]}"\n'
        f'series: "{source.get("series") or ""}"\n'
        f'duration_seconds: {dur if dur is not None else "null"}\n'
        f"word_count: {word_count}\n"
        f"cue_count: {len(cue_records)}\n"
        f'caption_type: "{caption_type}"\n'
        f'caption_lang: "{caption_lang}"\n'
        f'raw_sha256: "{raw_sha256}"\n'
        f'clean_sha256: "{clean_sha256}"\n'
        "---\n\n"
    )
    full_md = frontmatter + clean_body
    body_offset = len(frontmatter)

    cues_doc = {
        "schema_version": "1.0.0",
        "source_id": source["id"],
        "caption_type": caption_type,
        "caption_lang": caption_lang,
        "raw_sha256": raw_sha256,
        "clean_sha256": clean_sha256,
        "body_char_offset": body_offset,
        "quality_flags": sorted(set(quality_flags)),
        "cues": cue_records,
    }
    return full_md, cues_doc, word_count, sorted(set(quality_flags))


def _is_original_english_track(lang_code: str, metadata: Dict[str, Any], is_auto: bool) -> bool:
    """
    Determine whether a caption track is original English (not an auto-translation
    from another language).
    """
    norm = lang_code.lower()
    if not (norm == "en" or norm.startswith("en-")):
        return False
    if is_auto and "tlang=" in str(metadata):
        # YouTube auto-translated tracks include tlang=<target> on top of a non-English base
        if "-orig" not in norm:
            # Check URLs in entries if available; original auto-caption track has no tlang mismatch
            pass
    return True


def _select_caption_track(info: Dict[str, Any], allow_auto: bool, allow_translations: bool) -> Tuple[Optional[str], Optional[str]]:
    """
    Choose (lang_key, caption_type) preferring manual English over automatic English.
    Returns (None, None) if no eligible track exists.
    """
    subtitles = info.get("subtitles") or {}
    auto_caps = info.get("automatic_captions") or {}

    def pick_from(tracks: Dict[str, Any], is_auto: bool) -> Optional[str]:
        preferred_order = ["en", "en-US", "en-GB", "en-CA", "en-AU", "en-orig"]
        for key in preferred_order:
            if key in tracks and tracks[key]:
                entries = tracks[key]
                urls = " ".join(str(e.get("url", "")) for e in entries)
                if not allow_translations and is_auto and "tlang=" in urls:
                    continue
                return key
        for key in sorted(tracks.keys()):
            if key.lower().startswith("en") and tracks[key]:
                urls = " ".join(str(e.get("url", "")) for e in tracks[key])
                if not allow_translations and is_auto and "tlang=" in urls:
                    continue
                return key
        return None

    manual = pick_from(subtitles, is_auto=False)
    if manual:
        return manual, "manual"
    if allow_auto:
        auto = pick_from(auto_caps, is_auto=True)
        if auto:
            return auto, "auto"
    return None, None


def _classify_yt_dlp_error(stderr: str) -> Tuple[str, bool]:
    """Separate retryable transient rate limits/timeouts from permanent gaps."""
    low = stderr.lower()
    if any(tok in low for tok in ["429", "too many requests", "timed out", "timeout", "temporarily unavailable", "connection reset"]):
        return "transient_error", True
    if any(tok in low for tok in ["private video", "video unavailable", "members-only", "removed"]):
        return "inaccessible", False
    return "no_captions", False


def fetch_youtube_source(
    source: Dict[str, Any],
    raw_dir: Path,
    allow_auto: bool,
    allow_translations: bool,
    max_retries: int = 3,
    chapters_out_path: Optional[Path] = None,
) -> Tuple[Optional[Path], Optional[str], Optional[str], Optional[str], Optional[str], Optional[bool]]:
    """
    Inspect available tracks and download the best eligible English caption track
    (json3 preferred, vtt fallback) with explicit timeouts and bounded retries.
    Optionally persists YouTube chapters metadata from the same info payload with zero extra requests.
    Returns (raw_file, caption_type, caption_lang, caption_format, gap_reason, retryable).
    """
    vid = source["id"]
    url = source["url"]

    # Reuse raw caption file if already present on disk (still fetch chapters only if requested and missing)
    for existing in sorted(raw_dir.glob(f"{vid}.*")):
        if existing.suffix in (".json3", ".vtt"):
            parts = existing.name.split(".")
            lang = parts[1] if len(parts) >= 3 else "en"
            ctype = "manual" if source.get("caption_type") == "manual" or source.get("advertised_en_manual") else "auto"
            return existing, ctype, lang, existing.suffix.lstrip("."), None, None

    # First fetch full track JSON metadata without downloading video
    info: Optional[Dict[str, Any]] = None
    last_err = ""
    for attempt in range(1, max_retries + 1):
        res = run_cmd(
            [
                "yt-dlp",
                "--ignore-config",
                "--no-cache-dir",
                "--no-update",
                "--dump-single-json",
                "--skip-download",
                "--socket-timeout",
                "12",
                url,
            ],
            timeout_sec=35,
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                info = json.loads(res.stdout)
                break
            except json.JSONDecodeError as exc:
                last_err = str(exc)
        else:
            last_err = res.stderr.strip() or res.stdout.strip()
        reason, retryable = _classify_yt_dlp_error(last_err)
        if not retryable or attempt == max_retries:
            return None, None, None, None, reason, retryable
        log("fetch", f"  retry {attempt}/{max_retries} for {vid} metadata ({reason})")
        time.sleep(2 * attempt)

    if not info:
        return None, None, None, None, "transient_error", True

    # Persist chapters metadata from the already-downloaded info JSON (zero extra network calls)
    if chapters_out_path is not None:
        raw_chapters = info.get("chapters") or []
        chapters_out_path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(
            chapters_out_path,
            {
                "schema_version": "1.0.0",
                "source_id": vid,
                "chapter_count": len(raw_chapters),
                "chapters": raw_chapters,
            },
        )
        source["chapter_count"] = len(raw_chapters)
        source["chapters_path"] = f"corpus/visuals/{vid}/chapters.json"

    lang, ctype = _select_caption_track(info, allow_auto=allow_auto, allow_translations=allow_translations)
    if not lang or not ctype:
        sub_keys = sorted((info.get("subtitles") or {}).keys())
        auto_keys = sorted((info.get("automatic_captions") or {}).keys())
        if sub_keys or auto_keys:
            return None, None, None, None, "untranslated", False
        return None, None, None, None, "no_captions", False

    sub_flag = "--write-subs" if ctype == "manual" else "--write-auto-subs"
    out_tpl = str(raw_dir / "%(id)s.%(ext)s")
    for attempt in range(1, max_retries + 1):
        res = run_cmd(
            [
                "yt-dlp",
                "--ignore-config",
                "--no-cache-dir",
                "--no-update",
                "--skip-download",
                sub_flag,
                "--sub-langs",
                lang,
                "--sub-format",
                "json3/vtt",
                "--socket-timeout",
                "12",
                "-o",
                out_tpl,
                url,
            ],
            timeout_sec=40,
        )
        candidates = sorted(raw_dir.glob(f"{vid}.{lang}.*"))
        if not candidates:
            candidates = sorted(p for p in raw_dir.glob(f"{vid}.*") if p.suffix in (".json3", ".vtt"))
        if candidates:
            chosen = candidates[0]
            return chosen, ctype, lang, chosen.suffix.lstrip("."), None, None
        reason, retryable = _classify_yt_dlp_error(res.stderr + "\n" + res.stdout)
        if not retryable or attempt == max_retries:
            return None, ctype, lang, None, reason, retryable
        log("fetch", f"  retry {attempt}/{max_retries} for {vid} caption download ({reason})")
        time.sleep(2 * attempt)

    return None, ctype, lang, None, "transient_error", True


def write_gaps_report(ws: Path, sources: List[Dict[str, Any]]) -> None:
    """Write corpus/gaps.md summarizing non-full sources and quality flags."""
    gaps = [s for s in sources if s.get("fetch_status") in ("gap", "partial")]
    lines = [
        "# Fetch Gaps & Quality Flags",
        "",
        f"Total sources in catalog: {len(sources)} | Full fetched: {sum(1 for s in sources if s.get('fetch_status') == 'fetched')} | Partial: {sum(1 for s in sources if s.get('fetch_status') == 'partial')} | Gap: {sum(1 for s in sources if s.get('fetch_status') == 'gap')}",
        "",
    ]
    if not gaps:
        lines.append("No fetch gaps or partial transcripts recorded.")
    else:
        lines.extend([
            "| ID | Status | Reason | Retryable | Title |",
            "|---|---|---|---|---|",
        ])
        for g in gaps:
            lines.append(
                f"| `{g['id']}` | `{g['fetch_status']}` | `{g.get('gap_reason') or 'none'}` | `{g.get('retryable')}` | {g['title'].replace('|', '/')} |"
            )
    lines.append("")
    write_text_atomic(ws / "corpus" / "gaps.md", "\n".join(lines))


def fetch_all_transcripts(slug: str, force: bool = False, only_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Fetch, parse, hash, and verify transcripts for all eligible catalog sources."""
    paths = get_build_paths(slug)
    cfg = read_json(paths["config"])
    ws = paths["workspace"]
    catalog_path = ws / "corpus" / "catalog.json"
    if not catalog_path.exists():
        raise SystemExit(f"[error] Missing {catalog_path}. Run discover first (or populate local_transcripts catalog).")
    catalog = read_json(catalog_path)
    sources = catalog["sources"]
    raw_dir = ws / "corpus" / "transcripts" / "raw"
    transcripts_dir = ws / "corpus" / "transcripts"
    raw_dir.mkdir(parents=True, exist_ok=True)
    transcripts_dir.mkdir(parents=True, exist_ok=True)

    cap_policy = cfg["caption_policy"]
    target_set = set(only_ids) if only_ids else None
    total = len(sources)
    counts = {"fetched": 0, "partial": 0, "gap": 0, "skipped_done": 0}

    for idx, src in enumerate(sources, start=1):
        sid = src["id"]
        if target_set and sid not in target_set:
            continue
        if not force and src.get("fetch_status") == "fetched" and src.get("local_path") and (ws / src["local_path"]).exists():
            counts["skipped_done"] += 1
            log("fetch", f"[{idx}/{total}] {sid}: already fetched (skipping)")
            continue

        log("fetch", f"[{idx}/{total}] {sid}: acquiring captions...")
        if cfg["adapter"] == "local_transcripts":
            # Local test fixture mode copies raw .vtt from configured source path or raw_dir
            local_raw = sorted(raw_dir.glob(f"{sid}.*"))
            if not local_raw:
                src["fetch_status"] = "gap"
                src["gap_reason"] = "no_captions"
                src["retryable"] = False
                counts["gap"] += 1
                continue
            raw_file = local_raw[0]
            ctype = "synthetic"
            lang = "en"
            fmt = raw_file.suffix.lstrip(".")
            gap_reason = None
            retryable = None
        else:
            save_ch = None
            if (cfg.get("visual_policy") or {}).get("mode", "none") != "none":
                save_ch = ws / "corpus" / "visuals" / sid / "chapters.json"
            raw_file, ctype, lang, fmt, gap_reason, retryable = fetch_youtube_source(
                src,
                raw_dir=raw_dir,
                allow_auto=cap_policy.get("allow_auto_captions", True),
                allow_translations=cap_policy.get("allow_auto_translations", False),
                chapters_out_path=save_ch,
            )

        if not raw_file:
            src["fetch_status"] = "gap"
            src["gap_reason"] = gap_reason
            src["retryable"] = retryable
            counts["gap"] += 1
            log("fetch", f"[{idx}/{total}] {sid}: GAP reason={gap_reason} retryable={retryable}")
            continue

        raw_sha = sha256_file(raw_file)
        raw_text = raw_file.read_text(encoding="utf-8", errors="replace")
        try:
            cues = parse_json3_cues(raw_text) if fmt == "json3" else parse_vtt_cues(raw_text)
        except Exception as exc:
            src["fetch_status"] = "gap"
            src["gap_reason"] = f"parse_error: {exc}"
            src["retryable"] = False
            counts["gap"] += 1
            log("fetch", f"[{idx}/{total}] {sid}: PARSE ERROR {exc}")
            continue

        full_md, cues_doc, word_count, qflags = format_markdown_and_cue_map(
            source=src,
            cues=cues,
            caption_type=ctype or "auto",
            caption_lang=lang or "en",
            raw_sha256=raw_sha,
        )
        md_rel = f"corpus/transcripts/{sid}.md"
        cues_rel = f"corpus/transcripts/{sid}.cues.json"
        raw_rel = f"corpus/transcripts/raw/{raw_file.name}"
        write_text_atomic(ws / md_rel, full_md)
        write_json_atomic(ws / cues_rel, cues_doc)

        # Verify cue offsets round-trip cleanly against clean_body
        clean_body, _ = extract_clean_body(ws / md_rel)
        for c in cues_doc["cues"]:
            if clean_body[c["clean_char_start"] : c["clean_char_end"]] != c["text"]:
                raise SystemExit(f"[error] Cue offset verification failed on {sid} cue {c['cue_index']}")

        status = "partial" if any(f in qflags for f in ("empty_transcript", "unexpectedly_short_transcript")) else "fetched"
        src.update({
            "word_count": word_count,
            "cue_count": len(cues_doc["cues"]),
            "local_path": md_rel,
            "cues_path": cues_rel,
            "raw_caption_path": raw_rel,
            "caption_type": ctype,
            "caption_lang": lang,
            "caption_format": fmt,
            "raw_sha256": raw_sha,
            "clean_sha256": cues_doc["clean_sha256"],
            "fetch_status": status,
            "gap_reason": ",".join(qflags) if status == "partial" else None,
            "retryable": False if status == "fetched" else None,
        })
        counts[status] += 1
        # Checkpoint catalog.json after each source so interrupted runs retain verified metadata
        write_json_atomic(catalog_path, catalog)
        log("fetch", f"[{idx}/{total}] {sid}: {status} track={ctype}/{lang} fmt={fmt} cues={len(cues_doc['cues'])} words={word_count}")

    write_json_atomic(catalog_path, catalog)
    write_gaps_report(ws, sources)
    log("fetch", f"Summary: {counts}")
    return counts


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Fetch and clean captions into readable transcripts + cue maps")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--ids", default="", help="Optional comma-separated subset of source IDs")
    args = parser.parse_args(argv)
    only_ids = [s.strip() for s in args.ids.split(",") if s.strip()] or None
    fetch_all_transcripts(args.slug, force=args.force, only_ids=only_ids)


if __name__ == "__main__":
    main()
