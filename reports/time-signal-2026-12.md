# Continuous elapsed-time signal (idea 4) — 2026-12-10

**Question.** Does an elapsed-time line on every model call
(`[Time: N min elapsed of this run's M min limit.]`, `OMNIS_TIME_SIGNAL=continuous`,
omnis c39527b) help unattended runs, compared with today's notes (only past half of
the limit)? Spec: omnis `docs/superpowers/specs/2026-12-10-time-signal-design.md`.

**Setup.** Harbor TB4, 4 tasks (cargo-flight-dispatch, fin-saccr-rwa,
production-planning, sound-change-cascade), Verda DeepSeek 4.1 Flash, agent limit
59 min. Both arms launched together (3 trials in parallel each), twice: 24 trials per
arm. One continuous trial excluded (Verda 429, sound-change-cascade). Signal checked
on the bench binary against a fake model: present from the first call. Endings labelled
by Sonnet 5.5 (`stop-judge/replay.py`).

| | checks | cost | unfinished endings | trials on the time limit |
|---|---|---|---|---|
| A, notes past half (24) | 187 + 191 | $1.70 + $1.53 = **$3.23** | **0–1** | 0 |
| B, continuous (23) | 195 + 179 (+1 trial out) | $0.57 + $0.48 = **$1.05** | **5–6** | 0 |

Checks per task (6 trials each, B sound-change 5): cargo 157 → 171, fin-saccr 117 →
116, production-planning **74 → 62**, sound-change 5/7 in every scored trial of both.

**What the signal does.** B works much less: 1,044 model calls vs 3,229 (run 1), the
reviewer called once vs 6 times. It stops early: in run 2, a cargo trial ended after
82 s of 59 min with two required files "not yet written"; two production-planning
trials ended at 82–147 s handing a decision back to a user who cannot answer; a
fin-saccr trial ended listing the fixes it was about to make. The named-stops rule in
the unattended contract and the CLI auto-continue did not catch them. This is the
guide's warning (under time pressure the model searches and verifies less), seen at
2–4 % of the time used.

**Verdict.** Not shipped. No trial reached the limit in either arm, so the gain the
signal was meant to buy is not observable on these tasks, and the cost saving comes
from early stops (×5–6) and less verification, with production-planning worse.
