"""
Shared paths, atomic I/O, locking, hashing, schema checks, and preflight utilities
for the framewerx builder pipeline.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

BUILDER_REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_WORK_ROOT = BUILDER_REPO_ROOT / ".build"
SCHEMAS_DIR = BUILDER_REPO_ROOT / "schemas"
TEMPLATES_DIR = BUILDER_REPO_ROOT / "templates"


def resolve_publish_root(dest_root: Optional[Path] = None) -> Path:
    """
    Resolve target library root portably: explicit CLI/arg path > FRAMEWERX_LIBRARY_ROOT
    env var > ./libraries relative to the current working directory.
    """
    if dest_root is not None:
        return Path(dest_root).expanduser().resolve()
    env_root = os.environ.get("FRAMEWERX_LIBRARY_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    return (Path.cwd() / "libraries").resolve()


# Backward-compatible constant pointing to the portable local default; prefer resolve_publish_root().
DEFAULT_PUBLISH_ROOT = resolve_publish_root()

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# macOS iCloud Drive / FileProvider appends " 2", " 3", ... before extension on conflicted placeholders
ICLOUD_CONFLICT_RE = re.compile(r" \d+(?:\.[^/]+)?$")
ALLOWED_KINDS = {
    "insight",
    "tactic",
    "diagnostic",
    "anti-pattern",
    "definition",
    "metric",
    "framework",
}
ALLOWED_STATUSES = {"active", "retired", "superseded"}
ALLOWED_EVIDENCE_TYPES = {
    "recommendation",
    "anecdote",
    "reported_measurement",
    "illustration",
    "forecast",
    "definition",
    "framework_structure",
}
ALLOWED_SPEAKER_ROLES = {
    "host",
    "guest",
    "attributed_quote",
    "challenged_view",
    "unknown",
}
ALLOWED_RELATIONS = {
    "implements",
    "requires",
    "measures",
    "qualifies",
    "contrasts",
    "supports",
    "example_of",
    "supersedes",
}
ALLOWED_REJECT_REASONS = {
    "filler",
    "promotion",
    "anecdote_no_claim",
    "duplicate_restatement",
    "unsupported_fragment",
    "garbled_unverifiable",
}
ALLOWED_VISUAL_DEPS = {"none", "helpful", "required"}
ALLOWED_VISUAL_ROLES = {
    "primary",
    "before",
    "after",
    "diagram",
    "ui_setting",
    "bad_example",
    "good_example",
    "comparison_strip",
}
ALLOWED_VISUAL_SOURCES = {"storyboard", "keyframe", "comparison_strip"}


def log(stage: str, msg: str) -> None:
    """Print consistent progress status lines for utility script observability."""
    print(f"[{stage}] {msg}", flush=True)


def utc_now_iso() -> str:
    """Return current UTC timestamp in strict Z ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(ts: str) -> datetime:
    """Parse an ISO-8601 UTC string (ending in Z or offset) into an aware datetime."""
    cleaned = ts.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_slug(slug: str) -> str:
    """Ensure slug contains only lowercase alphanumeric characters and hyphens."""
    if not SLUG_RE.match(slug):
        raise SystemExit(f"[error] Invalid framework slug '{slug}'. Expected ^[a-z0-9][a-z0-9-]*$")
    return slug


def get_build_paths(slug: str) -> Dict[str, Path]:
    """Return all standard directory paths inside .build/<slug>/ for safe isolation."""
    base = BUILD_WORK_ROOT / slug
    return {
        "base": base,
        "config": base / "config" / "framework.json",
        "workspace": base / "workspace",
        "staged": base / "staged",
        "backups": base / "backups",
        "batches": base / "batches",
        "reports": base / "reports",
        "lock": base / ".publish.lock",
    }


def sha256_text(text: str) -> str:
    """Compute SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of an existing file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> Any:
    """Read and parse a UTF-8 JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, data: Any, indent: int = 2) -> None:
    """Write JSON atomically via temp file + os.replace to prevent partial writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_text_atomic(path: Path, text: str) -> None:
    """Write UTF-8 text atomically via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_jsonl_atomic(path: Path, rows: List[Dict[str, Any]]) -> None:
    """Write sorted JSONL records atomically with compact deterministic separators."""
    lines = [json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows]
    content = ("\n".join(lines) + "\n") if lines else ""
    write_text_atomic(path, content)


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Read a JSONL file into a list of dicts, skipping blank lines."""
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            rows.append(json.loads(stripped))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {path}:{lineno}: {exc}") from exc
    return rows


def extract_clean_body(md_path: Path) -> Tuple[str, int]:
    """
    Split a transcript markdown file into (clean_body, body_char_offset).
    Clean character offsets in .cues.json and evidence_spans are anchored relative
    to clean_body so YAML frontmatter edits never invalidate character spans.
    """
    raw = md_path.read_text(encoding="utf-8")
    if raw.startswith("---\n"):
        end_idx = raw.find("\n---\n", 4)
        if end_idx != -1:
            offset = end_idx + len("\n---\n")
            # Skip optional single leading blank line after frontmatter separator
            if offset < len(raw) and raw[offset] == "\n":
                offset += 1
            return raw[offset:], offset
    return raw, 0


@contextmanager
def publish_lock(lock_path: Path, timeout_sec: float = 5.0) -> Iterator[None]:
    """Acquire an exclusive filesystem lock to prevent concurrent builds/publishes."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_sec
    fd: Optional[int] = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.write(fd, f"pid={os.getpid()} utc={utc_now_iso()}\n".encode("utf-8"))
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                existing = lock_path.read_text(encoding="utf-8", errors="ignore").strip()
                raise SystemExit(
                    f"[error] Concurrent build/publish locked ({lock_path}): {existing}"
                )
            time.sleep(0.2)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        if lock_path.exists():
            lock_path.unlink()


def is_icloud_conflict_name(name: str) -> bool:
    """Return True if a filename matches a macOS iCloud Drive / FileProvider conflict copy (e.g. 'README 2.md')."""
    return bool(ICLOUD_CONFLICT_RE.search(name))


def copytree_ignore_icloud(dir_path: str, names: List[str]) -> Set[str]:
    """Ignore Finder metadata and macOS iCloud conflict placeholder files during shutil.copytree."""
    ignored: Set[str] = set()
    for name in names:
        if name == ".DS_Store" or is_icloud_conflict_name(name):
            full = Path(dir_path) / name
            if not full.is_dir():
                ignored.add(name)
    return ignored


def purge_icloud_conflicts(root: Path) -> int:
    """Walk root and unlink stray .DS_Store and iCloud conflict placeholder files (* <N>.*)."""
    if not root.exists():
        return 0
    removed = 0
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for fn in filenames:
            if fn == ".DS_Store" or is_icloud_conflict_name(fn):
                target = Path(dirpath) / fn
                try:
                    target.unlink()
                    removed += 1
                except FileNotFoundError:
                    pass
    if removed:
        log("cleanup", f"Removed {removed} stray iCloud conflict/.DS_Store file(s) from {root}")
    return removed


def safe_rmtree(path: Path) -> None:
    """Remove a directory tree reliably on macOS APFS/FileProvider with brief retry."""
    if not path.exists():
        return
    last_exc: Optional[Exception] = None
    for attempt in range(4):
        try:
            shutil.rmtree(path)
            return
        except OSError as exc:
            last_exc = exc
            time.sleep(0.15 * (attempt + 1))
    # Fallback to rm -rf for transient APFS scandir EAGAIN errors
    res = subprocess.run(["rm", "-rf", str(path)], text=True, capture_output=True, timeout=15, check=False)
    if res.returncode != 0 or path.exists():
        raise last_exc or OSError(f"Failed removing {path}: {res.stderr}")


def run_cmd(cmd: List[str], timeout_sec: int = 60, cwd: Optional[Path] = None) -> subprocess.CompletedProcess[str]:
    """Run an external subprocess with an explicit timeout and captured UTF-8 output."""
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
        timeout=timeout_sec,
        check=False,
    )


def _nearest_existing_parent(path: Path) -> Path:
    """Walk upward until an existing directory is found so preflight stays read-only."""
    cur = path
    while not cur.exists() and cur != cur.parent:
        cur = cur.parent
    return cur


def check_preflight(
    require_yt_dlp: bool = True,
    require_visual_tools: bool = False,
    dest_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Verify Python SQLite FTS5 support, yt-dlp availability, optional visual tools
    (ffmpeg, ffprobe, tesseract), and publish root writability without creating
    unrelated directories on disk.
    Checks the exact running Python interpreter's sqlite3 module rather than CLI sqlite3.
    """
    log("preflight", "Checking Python SQLite FTS5 capability...")
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE _fts_test USING fts5(content)")
        conn.execute("INSERT INTO _fts_test(content) VALUES ('hello world')")
        row = conn.execute("SELECT content FROM _fts_test WHERE _fts_test MATCH 'hello'").fetchone()
        conn.close()
        if not row:
            raise RuntimeError("FTS5 query returned no match")
    except Exception as exc:
        raise SystemExit(f"[error] Python sqlite3 FTS5 check failed: {exc}") from exc

    yt_dlp_path = shutil.which("yt-dlp")
    yt_dlp_version = None
    if yt_dlp_path:
        res = run_cmd([yt_dlp_path, "--version"], timeout_sec=10)
        if res.returncode == 0:
            yt_dlp_version = res.stdout.strip()
    if require_yt_dlp and not yt_dlp_version:
        raise SystemExit("[error] yt-dlp not found or failed --version check.")

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    tesseract_path = shutil.which("tesseract")
    if require_visual_tools and (not ffmpeg_path or not ffprobe_path):
        raise SystemExit("[error] Visual pipeline requires ffmpeg and ffprobe on PATH.")

    publish_root = resolve_publish_root(dest_root)
    probe_dir = publish_root if publish_root.exists() else _nearest_existing_parent(publish_root)
    writable = os.access(probe_dir, os.W_OK)
    if not writable:
        raise SystemExit(f"[error] Publish root (or parent {probe_dir}) is not writable: {publish_root}")

    info = {
        "python_version": ".".join(map(str, os.sys.version_info[:3])),
        "sqlite_version": sqlite3.sqlite_version,
        "fts5": True,
        "yt_dlp_path": yt_dlp_path,
        "yt_dlp_version": yt_dlp_version,
        "ffmpeg_path": ffmpeg_path,
        "ffprobe_path": ffprobe_path,
        "tesseract_path": tesseract_path,
        "publish_root": str(publish_root),
        "publish_root_exists": publish_root.exists(),
        "publish_root_writable": writable,
    }
    log(
        "preflight",
        f"OK: Python {info['python_version']}, SQLite {info['sqlite_version']} (FTS5=true), "
        f"yt-dlp={yt_dlp_version}, ffmpeg={bool(ffmpeg_path)}, tesseract={bool(tesseract_path)}, "
        f"publish_root={publish_root}",
    )
    return info
