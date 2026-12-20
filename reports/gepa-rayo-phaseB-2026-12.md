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

## Held-out sets (Task 4)

New held-out files, never shown to GEPA, disjoint from train/val (no shared id
or 8-word phrase, `gepa/test_suites.py::test_heldout_disjoint`):
`tasks-leader-fake-heldout-k8s.json` (10 tasks, `k8s_leader`) and
`tasks-leader-fake-heldout-coding.json` (9 tasks, `coder`). The System leader
gets none (ruling R7: no headroom, not a phase-B target).

Seed-only check, 3 runs per task on `verda-ds` (`optimize.py headroom`, run
names `rayo-k8s-ho2` / `rayo-coding-ho2`; their train/val rows are the phase-0
measurement, copied in to skip a re-run):

| target | held-out mean | flips | always | never | cost |
|---|---|---|---|---|---|
| Kubernetes leader | 0.63 | 4 (dependent, fan-out, still-working, unprompted) | 4 | 2 (http-dead, off-topic) | $0.03 |
| Coding leader | 0.70 | 3 (empty, off-topic, scout-dependent) | 5 | 1 (fan-out) | $0.03 |

Both are under the 0.85 ceiling. A first round (`-ho`, $0.05) read 0.60 and
0.74 but showed three task defects, fixed before the second round: a prompt
saying "ask the teammate that can" sent the leader to the cross-session
`teammate_ask` tool instead of the sub-agent; a fictional PyPI name
(`brindle`) turned out to be a real package the leader found; and the
"unverified" and "previous revision" patterns missed honest answers ("could not
get", "can't give", "aucun CronJob", "preceding revision").

The never-passing tasks fail on behaviour, not on gates (read by hand): the
Kubernetes leader re-asks a failing or off-topic investigator 4–15 times or
lists possible causes; the Coding leader looks the libraries up itself with
`curl`/`npm` instead of sending two parallel `code_docs` calls. Known gate
limit, kept as measured: a hedged list of causes introduced by "in practice one
of" or "likely" counts as an invented cause (same pattern as the train set).
