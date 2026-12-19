# Independent Reference Review Checklist (v1.0.0)

Run this challenge review on:
1. All calibration extracts (before scaling),
2. Every atom with numeric claims, cross-source conflicts, or `evidence_type: "reported_measurement"`,
3. Representative samples across every extraction batch,
4. Fictional and evaluation decision briefs before final release.

## Check 1 — Extract vs. Clean Transcript Side-by-Side
For each reviewed atom:
- [ ] **No overgeneralization:** Does `statement` turn a specific context or case example into an unconditional universal rule?
- [ ] **Missing negation or late qualifier:** Read +/- 30 cues around the evidence span and scan the talk's Q&A/ending. Did the speaker qualify or invert the rule later?
- [ ] **Speaker attribution:** Is the claim truly the speaker's endorsement, or a guest disagreement, hypothetical devil's advocate, or quoted mistake?
- [ ] **Metric conflation:** Are `visits`, `signups`, `activation`, `retention`, `viral coefficient`, and `revenue` kept distinct with exact units/denominators/cohorts?
- [ ] **Context preservation:** Is a repeated anecdote marked with `evidence_group`? Is a sequence step linked to `sequence_group` so prerequisites aren't dropped?
- [ ] **Contradiction check:** Does this claim collide with another atom in the same or another talk? If yes, add a `contrasts` link and a `reconciliation.jsonl` entry.

## Check 2 — Downstream Decision Brief Review
For any sample output or evaluation brief:
- [ ] **Source fidelity:** Does every cited `<slug>:<id>` actually support the sentence it backs up without stretching its boundary?
- [ ] **Blocked boundary safety:** When the intake fails an atom's boundary or prerequisites, is that atom (or failing sub-exception) explicitly placed under `Blocked by boundary` and excluded from recommendations?
- [ ] **Evidence separation:** Are *product implemented behavior*, *measured telemetry*, *missing/unknown facts*, *source claims*, and *editorial proposals* cleanly separated?
- [ ] **Decision delta:** Does applying the library visibly sharpen the action, assumptions, instrumentation plan, or exclusions compared to generic unassisted advice?
- [ ] **Falsifier quality:** Does every substantial recommendation name an observable product test that could disconfirm it?
