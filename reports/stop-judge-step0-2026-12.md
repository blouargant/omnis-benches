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
