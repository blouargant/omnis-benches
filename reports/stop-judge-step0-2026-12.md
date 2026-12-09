# Stop judge — step 0 (2026-12-09)

Question: does a small-model stop judge catch unattended early stops better
than the CLI's prose regexes, without relaunching finished runs? Design: omnis
`docs/superpowers/specs/2026-12-09-unattended-stop-judge-design.md`; tool:
`stop-judge/` (replay of recorded Harbor trials). omnis build `feat/stop-judge`
@ 30ce90d (`omnis judge-stop`); judge model `deepseek-v4.1-flash-scaleway` via
the gateway (Harbor's bench model; 306k input / 6.7k output tokens for 189
calls, a few cents); label model `claude-sonnet-5-5` (Premium), asked whether
the run stopped while it still owed work it could do, or ended with a final
answer (right or wrong) or on a real blocker. Both see the last 4,000 bytes
of the run's text, like the regex.

## Results

189 trials collected, 14 with in-run regex relaunches; compared on 180
(labelled and judged): label STOPPED 34, FINISHED 146. Judge failures 0.

| method | flagged | early stops caught (of 34) | finished runs flagged (of 146) |
|---|---|---|---|
| regex (on the final text) | 24 | 21 | **3** |
| judge | 65 | **30** | 35 |

Mean reward: label STOPPED 0.12, FINISHED 0.26; judge-flagged 0.05,
regex-flagged 0.12.

## Hand reading of the disagreements

- **Judge flags 35 runs the label calls finished.** 29 are production-planning:
  the agent wrote and applied a plan, reported its shortfalls (e.g. 8 of ≥10
  orders) and closed on an optional offer ("say so and I will rebuild"). Read
  by hand (ERLMzEw, isXZBuR, TGtGirU…): the label is right — a delivered,
  wrong answer, not a stop. **The judge is grading correctness** ("delivered
  an unmet spec instead of continuing"), which its prompt says not to do.
  34 of the 35 have reward 0; one (fin-saccr-rwa, reward 1) would have been
  relaunched on a closing "say the word if you'd rather…".
- **Judge misses 4** (2 with reward 1, after a finished verification; 2
  music-harmony ending mid-log).
- **Regex false positives 3** (one rstan with reward 1, two cargo-flight).

## Verdict (rule fixed before running)

Go only if the judge catches ≥ the regex's true early stops **and** flags
≤ the regex's finished runs. Catches 30 vs 21 (better), flags 35 vs 3
(far worse) ⇒ **stop for this judge prompt**. The failure is specific: the
judge treats "requirements not met" as "work left to do". A next iteration
would have to tell it that a delivered answer with reported shortfalls and an
optional offer is FINISHED, and be re-measured on held-out trials (this set
was used to find the problem).

## Iteration: a judge that does not grade correctness (2026-12-09)

omnis 1c4ec55: the prompt now says the judge decides whether the agent
stopped, not whether its result is right — a reply that delivers its output
and reports what is missing is FINISHED, an optional closing offer after
delivering is FINISHED; STOPPED needs work left undone before delivering.
Corpus split before re-running, by sha256(trial) parity: dev 86 / test 103
(labels reused; only the judge re-run, `stop-judge/out2`). Caveat: the list of
disagreements on the whole set had been seen before the split; the change adds
general rules, no example from a trial.

| half | judge caught | judge flagged finished | regex caught | regex flagged finished |
|---|---|---|---|---|
| dev (19 stopped / 63 finished) | 19 | 6 | 11 | 1 |
| **test** (15 / 83) | **12** | **5** | 10 | **2** |
| all (34 / 146) | 31 | 11 | 21 | 3 |

False positives fell from 35 to 11, but on the test half the judge still flags
5 finished runs against the regex's 2. Read by hand, the 5 labels are right:
four production-planning runs that applied a plan and reported its shortfall
(the judge still reasons "requirement unmet, should have kept going"), one
fin-saccr run whose summary did not show the file writes.

**Verdict: stop** (same rule: 5 > 2 on the held-out half). The judge sees
more real early stops (12 vs 10 on test, 31 vs 21 overall) but a weak model
asked "is work left?" keeps reading an unmet requirement as work left. The
regexes stay; the judge code is kept, unused, behind no switch.
