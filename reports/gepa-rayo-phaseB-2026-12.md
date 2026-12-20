# GEPA tool with Rayo's ideas — phase B (2026-12)

Design: `../omnis/docs/superpowers/specs/2026-12-20-gepa-rayo-features-design.md`;
plan: `docs/superpowers/plans/2026-12-20-gepa-rayo-features.md`. Agent under test:
`deepseek-4-1-flash-1017` on Verda (`verda-ds`); proposals on `premium`.

## Phase 0 — headroom (2026-12-20)

Seed text, 5 runs per task on `verda-ds`, scripted sub-agents. Rule: a target
qualifies with a seed score in [0.3, 0.85] and at least 3 flip tasks.

| target | split | mean | flips | always | never | cost / eval |
|---|---|---|---|---|---|---|
| System leader | train | 0.91 | 6 | 15 | 0 | $0.0005 |
| | val | 0.80 | 2 | 3 | 0 | $0.0006 |
| | heldout | 0.98 | 1 | 8 | 0 | $0.0039 |
| Kubernetes leader | train | 0.71 | 8 | 11 | 2 | $0.0011 |
| | val | 0.80 | 3 | 2 | 0 | $0.0013 |
| Coding leader | train | 0.69 | 13 | 6 | 1 | $0.0023 |
| | val | 0.72 | 3 | 2 | 0 | $0.0016 |

Kubernetes and Coding qualify; their held-out sets did not exist yet (written in
Task 4). The System leader does not (train 0.91, held-out 0.98: the same ceiling
that sank the first GEPA run) and is left out of phase B.

TB4 was not probed again: Verda headroom on it is already known
(`reports/harness-benches-study-2026-12-06.md`), and it joins phase A.

Phase-0 spend: $0.66. An evaluation (one task × one run) costs $0.001–0.004 on
Verda, far below the $3–6 per tool run first estimated: the budget is not the
constraint in phase B, time is.

Note: omnis prices the scripted sub-agents at the leader's price, so recorded
costs slightly overstate evaluation cost — the same in every arm.
