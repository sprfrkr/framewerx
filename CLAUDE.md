# CLAUDE.md (framewerx builder)

The canonical agent contract for this repository lives in [`AGENTS.md`](AGENTS.md), [`Insights.md`](Insights.md), [`contracts/reference-contract.md`](contracts/reference-contract.md), and [`RUNBOOK.md`](RUNBOOK.md).

Read `AGENTS.md` and `Insights.md` before changing pipeline code or running a build.

## Useful Commands
```bash
python3 -m unittest discover -s tests
python3 -m builder preflight --no-yt-dlp
python3 -m builder next --slug <slug>
python3 -m builder status --slug <slug>
```
