# Security Policy

## Reporting a Vulnerability
If you discover a security issue in `framewerx` (such as path traversal during archive/visual extraction, command injection via video IDs or URLs, or unsafe symlink/overwrite behavior during `publish`), please open a private security advisory on GitHub instead of posting exploit details in a public issue.

## Security Model Notes
- **Subprocess safety:** External CLIs (`yt-dlp`, `ffmpeg`, `ffprobe`, `tesseract`) are invoked with argument arrays (never `shell=True`) and bounded timeouts.
- **Leading-hyphen IDs:** YouTube video IDs beginning with `-` are passed safely in `query_atoms.py` and external invocations using explicit `--` argument separators where required.
- **Read-only consumer runtime:** Published libraries open `insights/atoms.db` in read-only URI mode (`mode=ro`) and never write inside the library root.
- **Local-only processing:** `framewerx` makes outbound requests only when you explicitly invoke `discover`, `fetch`, or `visuals` against YouTube. Compiled libraries run 100% offline.
- **No bundled secrets or credentials:** `framewerx` requires no API keys and never stores cookies or auth tokens.
