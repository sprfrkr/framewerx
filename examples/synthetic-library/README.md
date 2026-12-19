# Synthetic Text + Visual Demo Library

This directory ships a **100% offline, zero-network** example library demonstrating the full `framewerx` pipeline using tiny original WebVTT captions and 312-byte placeholder JPEGs:

- Rolling WebVTT overlap cleanup (`demo_01.en.vtt`)
- Exact verbatim quote anchoring & cue offset mapping
- Visual keyframes with SHA-256 verification and `visual_anchors` (`demo_01-002`)
- Spoken-vs-screen discrepancy note (`3.1:1` spoken vs `4.8:1 PASS` fixture in `visual_anchors[].visual_diff_note`)
- Host/guest conditional qualification (`-demo_02-001` vs `-demo_02-002`)
- Leading-hyphen YouTube source ID handling (`-demo_02`)
- Agent-agnostic `AGENTS.md` + `scripts/query_atoms.py` plus generated `CLAUDE.md` and Cursor adapters

## Run It
```bash
# Build, verify, evaluate, and publish to ./libraries/synthetic-demo
python3 examples/synthetic-library/build_demo.py

# Or publish to a custom location (or keep staged only)
python3 examples/synthetic-library/build_demo.py --dest-root /tmp/framewerx-demo
python3 examples/synthetic-library/build_demo.py --staged-only
```

## Query the Published Library
```bash
python3 libraries/synthetic-demo/scripts/query_atoms.py brief "batch delete dry run" --explain
python3 libraries/synthetic-demo/scripts/query_atoms.py search "contrast ratio" --json
python3 libraries/synthetic-demo/scripts/query_atoms.py get -demo_02-001 --full
python3 libraries/synthetic-demo/scripts/query_atoms.py related -demo_02-002
python3 libraries/synthetic-demo/scripts/query_atoms.py evidence demo_01-002
```
