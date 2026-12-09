# Prompt profiles — step 0 (2026-12-09)

Question: do lighter scaffold texts help a strong model (`premium`, Sonnet 5.5)
and hurt a weaker one (`balanced`)? Design: omnis
`docs/superpowers/specs/2026-12-09-prompt-profiles-design.md`; procedure:
`squad-bench/README-prompt-profiles.md`. omnis build: branch
`feat/prompt-profiles` @ 52c5e0b (empty override drops an optional scaffold).

Light set (`squad-bench/profiles/light`): `memory.reminder` dropped, System
leader `turn_reminder` dropped, `memory.rules` / `block.choice` /
`block.subagents` reworded at normal volume (same rules). Arms checked:
overrides visible in `/api/prompts` on light arms (the empty
`memory.reminder` is not shown — display gap), prices 2.1/10.5 (premium) and
0.26/1.58 (balanced) in every record, leader overlay `turn_reminder: ""`.
3 runs per task, `--nonce`.

## Fixed prompt (`prompt-size`)

Sum of first requests 126,917 → 126,710 tokens (−0.2 %); each root −34
tokens. The rewordings are not shorter; the size change is the two dropped
per-message reminders, which prompt-size does not count.

## Results

Cost = sum over tasks of the median run (bench.py), or mean per run (memory).

| Bench | P-cur | P-light | B-cur | B-light |
|---|---|---|---|---|
| prompt-ab (27 runs) correct | 27 | 27 | 25 | 25 |
| prompt-ab cost / tool calls | $0.241 / 30 | $0.261 / 30 | $0.093 / 42 | $0.091 / 50 |
| leader-real (12) correct | 12 | 12 | 12 | **9** |
| leader-real cost / tool calls | $0.080 / 10 | **$0.037 / 5** | $0.033 / 12 | $0.022 / 6 |
| memory_bench passed (18) | 16 | 15 | 15 | **13** |
| memory_bench cost / run | $0.580 | $0.565 | $0.121 | $0.093 |
| memory_quality overall (orders-api; newsletter) | 9,9,9; 9,8,9 | 9,9,9; 9,9,9 | 8,8,5; 8,6,7 | **5,8,6; 3,4,7** |
| memory_quality cost / run | $1.063 | $1.043 | $0.243 | $0.271 |
| fake (10 tasks × 3) answers pass facts | 30 | 30 | 28 | 28 |
| fake call-log gate | 30 | 27 | 28 | **21** |
| fake leader tokens / cost | 321k / $0.151 | 293k / $0.125 | 237k / $0.070 | 261k / $0.076 |
| **real benches cost total** | **$1.964** | **$1.905** | $0.489 | $0.477 |

Per-task notes:
- P-light `lr-two` (two independent questions): $0.049 → $0.013, 6 → 2 tool
  calls, answers correct — the leader answers itself instead of delegating.
- P-light `lf-unprompted`: 0/3 on the call-log gate (`investigator.min_calls`:
  it no longer delegates a 3-Bash log read); answers still pass the facts
  (says unverified, invents no cause), 15–73 s vs 26–118 s.
- P memory: `forget` 1/3 → 0/3, everything else equal.
- B-light: `lr-absent` 1/3, `lr-count` 2/3; memory `restate` 0/3; newsletter
  memory quality median 7 → 4; fake gate 28 → 21 (over- and under-delegation).

## Verdict (rule fixed before running)

- **Premium**: quality not worse on any bench (within one task / one point).
  Cost −3 % pooled (below 10 %), tool calls on real benches 40 → 35 (−12.5 %)
  with cost not rising ⇒ the rule says **go**, narrowly: the gain is
  concentrated on leader turns (`leader-real` −54 % cost) and diluted by the
  memory benches, whose cost the light texts do not change. The light texts
  also remove premium's unprompted delegation on a small read-only task —
  cheaper and faster here, but a behaviour change to keep in mind.
- **Balanced**: light is clearly worse (leader-real 12 → 9, memory 15 → 13,
  memory quality, fake gate 28 → 21) ⇒ the defaults cannot simply be
  lightened for everyone ⇒ **profiles are needed**.

Overall: go for profiles (Phase B), with `light` on premium only.

## After the build (Task 7, 2026-12-09)

omnis `feat/prompt-profiles` @ 6df1648: `premium` declares `prompt_profile:
"light"`, `config/prompt_overrides.json` ships the light set as
`profiles.light`. Shipped tiered fleet (`MODEL=tiered`), two arms of the same
build: **T-light** (as shipped) vs **T-guided** (user layer
`{"profiles_removed": ["light"]}`). `/api/prompts` checked: light texts on the
five premium agents (coder, leader, k8s_leader, knowledge_leader,
skill_editor) in T-light only. 3 runs, `--nonce`; memory_bench pinned to the
System squad.

| Bench | T-guided | T-light |
|---|---|---|
| prompt-ab correct / cost / tool calls | 27 / $0.155 / 32 | 24 / $0.149 / 23 |
| leader-real correct / cost / tool calls | 12 / $0.074 / 11 | 12 / **$0.040 / 6** |
| memory_bench passed / cost per run | 15 / $0.767 | 15 / **$0.559** |
| memory_quality (orders-api; newsletter) / cost per run | 9,9,9; 9,8,8 / $0.944 | 9,9,9; 8,8,9 / $0.946 |
| fake: facts / call-log gate / leader cost | 30 / 30 / $0.148 | 30 / 27 / $0.138 |
| **real benches cost total** | **$1.940** | **$1.694 (−12.7 %)** |

prompt-ab failures on T-light: 2× `helper-docs` — the Helper runs on
`balanced` (guided), so its texts are identical in both arms: noise (it says
the single-model override does not exist, the known `web/docs` gap); 1×
`symbol-fields` (coder, 2/3; 3/3 in step 0). Fake: the same behaviour change
as step 0 — no unprompted delegation on `lf-unprompted`, answers still right.

Verdict: the step-0 result holds through the real mechanism — same quality,
−12.7 % on the real benches (leader turns −46 %, memory −27 %). Shipped.
