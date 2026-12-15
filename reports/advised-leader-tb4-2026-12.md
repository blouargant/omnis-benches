# Advised leader on TB4: a DeepSeek leader with Sonnet advisors (2026-12-14/15)

Question: does a DeepSeek leader that can call three Sonnet 5.5 advisors
(planner, checker, mentor) reach Sonnet's score for at most half its cost?
Design: `docs/superpowers/specs/2026-12-14-advised-leader-design.md`.
Data: `advised-leader-tb4-2026-12.jsonl` (one row per trial).

**Verdict: no.** The advisors bring the DeepSeek leader close to Sonnet's
score (84–86 % of the checks against 88 %, DeepSeek alone 63 %), but they
cost about as much as Sonnet doing the whole task: A projected at 78 % of S's
cost, A′ at 93 %, where the rule asked for ≤ 50 %. Campaign stopped at 17 of
24 A/A′ trials on the user's request once the cost side was settled (both arms
had already spent more than the 50 % budget of a full run).

## Setup

- Harbor TB4, tasks `cargo-flight-dispatch`, `fin-saccr-rwa`,
  `production-planning`, `sound-change-cascade`, k=3, 1 h per task
  (`AGENT_TIMEOUT_MULT=0.125`), omnis built from the omnis checkout's HEAD.
- Same leader `adv_lead` in every arm (tools fs/planning/bg/tests, a neutral
  instruction); variant `advised` in `harbor/make_sysconf.py`.
- DeepSeek: Verda `deepseek-4-1-flash-1017` ($/M 0.075 / 0.3 / 0.003 cache).
  Sonnet: shipped `premium` (`claude-sonnet-5-5`, 2.1 / 10.5 / 0.21 cache,
  profile light) through the gateway.
- Arms: **S** Sonnet alone; **D** DeepSeek alone; **A** DeepSeek + planner,
  checker (read-only) and a mentor that acts; **A′** same, mentor read-only
  (advises, the leader applies). A/A′ carry a `turn_reminder` (planner first,
  checker before done, mentor after two failures); unchanged after one
  tuning trial, where the leader called the advisors on its own.
- S and D ran together, then A and A′ together (Verda ≤ 6 parallel).

## Results

| Arm | Trials | Checks | % | Cost | Leader $ | Advisors $ | Calls p/c/m |
|---|---|---|---|---|---|---|---|
| S Sonnet alone | 12 | 241/273 | 88 % | $16.53 | 16.53 | — | — |
| D DeepSeek alone | 12 | 173/273 | 63 % | $1.99 | 1.89 | — | — |
| A mentor acts | 8 | 181/215 | 84 % | $9.03 | 0.43 | 8.60 | 6/14/3 |
| A′ mentor advises | 9 | 190/222 | 86 % | $11.19 | 0.90 | 10.28 | 9/6/4 |

Per task, mean checks and cost per trial (n trials):

| Task | S | D | A | A′ |
|---|---|---|---|---|
| cargo-flight-dispatch (/40) | 33.0 · $0.31 (3) | 24.7 · $0.03 (3) | 32.7 · $0.56 (3) | 34.0 · $0.90 (3) |
| fin-saccr-rwa (/24) | 24.0 · $1.11 (3) | 19.0 · $0.19 (3) | 23.0 · $1.91 (2) | 22.5 · $1.69 (2) |
| production-planning (/20) | 18.3 · $1.20 (3) | 9.0 · $0.28 (3) | 16.0 · $1.71 (2) | 16.5 · $2.34 (2) |
| sound-change-cascade (/7) | 5.0 · $2.89 (3) | 5.0 · $0.16 (3) | 5.0 · $0.10 (1) | 5.0 · $0.21 (2) |

Projected to 3 trials per task from these means: A 230/273 checks (84 %),
$12.8 (78 % of S); A′ 234/273 (86 %), $15.4 (93 % of S). Rule: ≥ 229 checks
and ≤ $8.27. A meets the quality half (barely), neither meets the cost half.

Total spend: $39.6 metered (tuning $0.86 + S + D + A + A′), plus the unmetered
part of the 7 trials stopped mid-run.

## Why the advisors are expensive

**Corrected after the A-resume run (below):** the first version of this report
said the advisors re-read the workspace without the cache. The event logs say
otherwise: the advisors' input was already 87 % cache reads in A. **Their cost
is what they write**: in A, $6.17 of the advisors' $8.60 is Sonnet output
(~73k output tokens per trial at $10.5/M: plans, check reports, their own
reasoning); uncached input is $1.48.

- 95 % of an advised trial's cost is the advisors (A: $8.60 of $9.03).
- On sound-change-cascade Sonnet alone spends $2.89 per trial for the same 5/7
  everyone gets; the advised leader spends $0.10–0.21. That task carries most
  of the gap between A and S.

## Caveats

- k=3 (k=2 for some A/A′ tasks after the stop): a difference under ~5 % of
  the checks is noise; per-task differences of 1–2 checks mean nothing.
- Sonnet cache-write tokens are billed at the input price (the event log has
  no cache-creation count); same convention for S and the advisors, so the
  ratio is not biased much, but both absolute Sonnet costs are slightly low.
- The leader called advisors in 16 of 17 A/A′ trials: delegation happened,
  so the result is about what the advisors cost, not about a weak leader
  failing to ask.

## What would change the answer (not tested)

- Shorter advisor output (the main cost, see the follow-up): concise plans and
  reports, a cap on their output tokens, no reasoning. A leader-written brief
  or a tool-call cap would save input, which is already mostly cached.
- Only the checker, once, at the end (the planner was the costliest single
  call; the mentor was rarely used).
- A task set where Sonnet alone is expensive for no gain (like
  sound-change-cascade) is where a cheap leader with a strong fallback wins.

## Follow-up: forced resume of the advisors (A-resume, 2026-12-15)

Question: does the cost drop if every advisor call continues the advisor's
previous session (its context kept, and cached for 1 h), without the leader
asking? In A/A′ the leader resumed 7 of 52 advisor calls.

- omnis branch `bench/forced-resume` (f95ef02, not for develop): agent.json
  `resume: "always"` (a call naming no session continues the caller's latest
  one), models.json `prompt_cache_ttl` (sent as the breakpoints' `ttl`), and
  the tokens written to the cache recorded in the event log
  (`CustomMetadata.cache_creation_tokens`). Checked first: the gateway honours
  `ttl: "1h"` on `claude-sonnet-5-5` and reads the cache on the next call.
- Harbor `RESUME=1`: the three advisors get `resume: "always"`, the Sonnet
  entry `prompt_cache_ttl: "1h"` and a cache-write price of 2× input ($4.2/M,
  Anthropic's 1 h write price). usage.py now bills written tokens at that
  price (older runs recorded none, so they pay the input price, as before).
- Same arm as A otherwise, same 4 tasks, k=3, 1 h.

| Arm | Checks | % | Cost | of S | Advisors $ | Advisor output $ |
|---|---|---|---|---|---|---|
| S Sonnet alone | 241/273 | 88 % | $16.53 | — | — | — |
| A (8 trials, projected to 12) | 230/273 | 84 % | $12.84 | 78 % | — | $6.17 for 8 trials |
| **A-resume** (12 trials) | **227/273** | **83 %** | **$12.64** | **76 %** | $12.01 | $7.98 |
| A-resume without the write premium | | | $11.30 | 68 % | | |

The two lines of A-resume differ by $1.34 of cache-write premium (1 h
writes cost 2× input), which earlier arms did not count; compared on the same
convention as A, A-resume is ~12 % cheaper. Advisor input went from 87 % to
91 % cache reads; the second call to an advisor did resume (planner 3,
checker 5, mentor 1 second calls). Quality is the same as A within noise
(83 % vs 84 %), just under the 229-check line.

**Verdict: no ship.** Forcing the resume does what it should on the input
side, but the input was not where the money went: advisor output is ~66 % of
an advised trial's cost and resume does not touch it. The only lever left on
this design is the advisors' output (shorter plans and reports, a cap on
output tokens, no reasoning), or a strong model with cheaper output.
