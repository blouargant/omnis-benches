# Progress reminder after silent tool steps (idea 5) — 2026-12-10

**Question.** Does a note after 5, 10, 15 silent model steps ("say in one or two
sentences what you are doing, in the same response as your next tool call") shorten
the long silent stretches users see in the web UI? Spec: omnis
`docs/superpowers/specs/2026-12-10-progress-reminder-design.md`; experiment
`OMNIS_PROGRESS_REMINDER` (omnis 3f838dd, branch deleted).

**Why it looked worth it.** In 50 real web turns with tools, the longest run of root
tool calls with no text between them was ≥ 5 in 28 turns, ≥ 10 in 14, max 33 — all the
long ones on the Knowledge squad (premium leader researching the web).

**Setup.** squad-bench, shipped tiered fleet, two servers from the same commit, arm B
with `OMNIS_PROGRESS_REMINDER=always`, arms run together, `--nonce`. New bench.py
metric `max_silent_calls`.

| suite | arm | runs | silent max per run | cost | correct |
|---|---|---|---|---|---|
| `tasks-prompt-ab.json` ×3 | A | 27 | ≤ 6 | $0.61 | 20 |
| | B | 27 | ≤ 10 | $0.59 | 21 |
| `tasks-modelcost.json` ×2 (Knowledge research) | A | 10 | 42 17 37 25 9 41 17 11 8 5 | $2.13 | — |
| | B | 10 | 48 5 38 22 10 50 13 33 15 9 | $2.56 | — |

The short suite never reaches 5 silent steps. On research, the reminder is delivered
(checked with a tool-calling fake model: a user message after the tool results at the
5th step) but the premium leader (Sonnet 5.5) ignores it: a debug run shows 13
consecutive tool-calling steps with no text, unchanged at steps 5 and 10.

**Verdict.** Dropped: no effect on the silences, cost not lower.
